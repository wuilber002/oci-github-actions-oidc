"""Exchange GitHub OIDC for an RPST and prepare a protected OCI profile for AIDP CLI."""
import base64
import json
import os
from pathlib import Path
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def die(message):
    raise SystemExit(message)


def request_json(opener, request, stage):
    try:
        with opener.open(request, timeout=45) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        die(f"{stage}: HTTP {exc.code}. Confira app, trust, policy e auditoria OCI.")
    except Exception:
        die(f"{stage}: falha de conexao ou resposta invalida; detalhes omitidos.")


def write_secret_file(path, data):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)


def output(name, value):
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        die("GITHUB_OUTPUT ausente. Execute dentro de um job GitHub Actions.")
    with open(output_path, "a", encoding="utf-8") as stream:
        stream.write(f"{name}={value}\n")


def main():
    required = (
        "OCI_REGION", "OCI_TENANCY_OCID", "OCI_AIDP_ID", "OCI_DOMAIN_URL",
        "OCI_CLIENT_ID", "OCI_CLIENT_SECRET", "EXPECTED_REPOSITORY",
        "EXPECTED_BRANCH", "OIDC_AUDIENCE", "OCI_RES_TYPE", "RUNNER_TEMP",
        "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
    )
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        die("Variaveis ausentes: " + ", ".join(missing))
    if os.environ.get("GITHUB_REPOSITORY") != os.environ["EXPECTED_REPOSITORY"]:
        die("Repositorio diferente do configurado.")
    if os.environ.get("GITHUB_REF") != "refs/heads/" + os.environ["EXPECTED_BRANCH"]:
        die("Branch diferente da autorizada.")

    domain = os.environ["OCI_DOMAIN_URL"].rstrip("/")
    parsed = urllib.parse.urlsplit(domain)
    if (parsed.scheme != "https" or not parsed.hostname
            or not parsed.hostname.endswith(".identity.oraclecloud.com")
            or parsed.username or parsed.password or parsed.path
            or parsed.query or parsed.fragment or parsed.port not in (None, 443)):
        die("OCI_DOMAIN_URL invalida para OCI comercial.")

    opener = urllib.request.build_opener(NoRedirect())
    oidc_url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    oidc_url += ("&" if "?" in oidc_url else "?") + urllib.parse.urlencode(
        {"audience": os.environ["OIDC_AUDIENCE"]}
    )
    jwt = request_json(opener, urllib.request.Request(oidc_url, headers={
        "Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
    }), "Solicitacao OIDC").get("value")
    if not isinstance(jwt, str) or not jwt:
        die("GitHub nao retornou um JWT OIDC.")
    print("::add-mask::" + jwt, flush=True)

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_der = private_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    basic = base64.b64encode(
        (os.environ["OCI_CLIENT_ID"] + ":" + os.environ["OCI_CLIENT_SECRET"]).encode()
    ).decode()
    print("::add-mask::" + basic, flush=True)
    payload = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
        "requested_token_type": "urn:oci:token-type:oci-rpst",
        "subject_token_type": "jwt",
        "subject_token": jwt,
        "public_key": base64.b64encode(public_der).decode(),
        "res_type": os.environ["OCI_RES_TYPE"],
        "rpst_exp": "20",
    }).encode()
    rpst = request_json(opener, urllib.request.Request(
        domain + "/oauth2/v1/token", data=payload, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic " + basic,
        }), "Troca JWT por RPST").get("token")
    if not isinstance(rpst, str) or rpst.count(".") != 2:
        die("OCI nao retornou um RPST JWT valido.")
    print("::add-mask::" + rpst, flush=True)
    print("::add-mask::" + private_pem.decode(), flush=True)

    temporary_root = Path(os.environ["RUNNER_TEMP"]).resolve()
    if not temporary_root.is_dir():
        die("RUNNER_TEMP nao aponta para um diretorio valido.")
    work = temporary_root / ("oci-rpst-" + uuid.uuid4().hex)
    work.mkdir(mode=0o700)
    key_file = work / "key.pem"
    token_file = work / "security-token"
    config_file = work / "config"
    write_secret_file(str(key_file), private_pem)
    write_secret_file(str(token_file), (rpst + "\n").encode())
    write_secret_file(str(config_file), (
        "[RPST]\n"
        f"tenancy={os.environ['OCI_TENANCY_OCID']}\n"
        f"region={os.environ['OCI_REGION']}\n"
        f"key_file={key_file}\n"
        f"security_token_file={token_file}\n"
    ).encode())
    if any(stat.S_IMODE(item.stat().st_mode) != 0o600
           for item in (key_file, token_file, config_file)):
        die("Nao foi possivel proteger os arquivos temporarios do RPST.")

    output("oci_config_file", str(config_file))
    output("oci_config_profile", "RPST")
    output("oci_security_token_file", str(token_file))
    output("oci_private_key_file", str(key_file))
    output("oci_region", os.environ["OCI_REGION"])
    output("oci_aidp_id", os.environ["OCI_AIDP_ID"])
    print("RPST obtido e profile OCI temporario preparado para a CLI AIDP.")
    print("Arquivos temporarios protegidos foram criados em RUNNER_TEMP; nenhum token foi exibido.")


if __name__ == "__main__":
    main()
