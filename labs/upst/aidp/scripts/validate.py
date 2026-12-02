"""GitHub OIDC -> OAuth AT or UPST; tokens and private keys stay in memory."""
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(opener, req, stage, expect_rejection=False):
    try:
        with opener.open(req, timeout=45) as response:
            body = json.load(response)
    except urllib.error.HTTPError as error:
        if expect_rejection and error.code in (400, 401, 403):
            print(f'Teste negativo aprovado: {stage} rejeitado com HTTP {error.code}.')
            return None
        sys.exit(f'{stage}: HTTP {error.code}. Confira app, trust, scope e permissoes. Corpo omitido.')
    except Exception:
        sys.exit(f'{stage}: falha de conexao ou resposta invalida. Detalhes omitidos.')
    if expect_rejection:
        sys.exit('FALHA: a troca foi aceita no teste negativo; revise as restricoes da trust e do app.')
    return body


def main():
    kind = os.environ.get('LAB_KIND', '')
    if kind not in ('oauth', 'upst'):
        sys.exit('LAB_KIND precisa ser oauth ou upst.')
    required = ['OCI_DOMAIN_URL', 'OCI_CLIENT_ID', 'OCI_CLIENT_SECRET', 'OIDC_AUDIENCE',
        'EXPECTED_REPOSITORY', 'EXPECTED_BRANCH', 'OCI_SERVICE_USER_ID',
        'ACTIONS_ID_TOKEN_REQUEST_URL', 'ACTIONS_ID_TOKEN_REQUEST_TOKEN']
    required += ['OCI_SCOPE'] if kind == 'oauth' else ['OCI_REGION', 'OCI_AIDP_ID', 'AIDP_WORKSPACE_KEY',
        'OCI_SERVICE_USER_OCID', 'EXPECTED_SUBJECT', 'GITHUB_WORKSPACE', 'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT']
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        sys.exit('Variaveis ausentes: ' + ', '.join(missing) + '. Execute configure.sh apply no repositorio correto.')
    if os.environ.get('GITHUB_REPOSITORY') != os.environ['EXPECTED_REPOSITORY'] or os.environ.get('GITHUB_REF') != 'refs/heads/' + os.environ['EXPECTED_BRANCH']:
        sys.exit('Repositorio ou branch diferente do autorizado. Nenhum token foi solicitado.')
    domain = os.environ['OCI_DOMAIN_URL'].rstrip('/')
    parts = urllib.parse.urlsplit(domain)
    if (parts.scheme != 'https' or not parts.hostname or not parts.hostname.endswith('.identity.oraclecloud.com')
            or parts.username or parts.password or parts.path or parts.query or parts.fragment or parts.port not in (None, 443)):
        sys.exit('OCI_DOMAIN_URL invalida para OCI comercial.')
    case = os.environ.get('TEST_CASE', 'positive')
    if case not in ('positive', 'wrong-audience', 'bad-secret'):
        sys.exit('TEST_CASE invalido.')
    opener = urllib.request.build_opener(NoRedirect())
    audience = os.environ['OIDC_AUDIENCE'] + ('-invalid' if case == 'wrong-audience' else '')
    url = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    url += ('&' if '?' in url else '?') + urllib.parse.urlencode({'audience': audience})
    jwt = request(opener, urllib.request.Request(url, headers={
        'Authorization': 'Bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}), 'Solicitacao OIDC').get('value')
    if not isinstance(jwt, str) or not jwt:
        sys.exit('GitHub nao retornou JWT.')
    print('::add-mask::' + jwt, flush=True)
    if kind == 'upst':
        try:
            claims = json.loads(base64.urlsafe_b64decode(jwt.split('.')[1] + '==='))
        except (IndexError, ValueError):
            sys.exit('OIDC do GitHub invalido.')
        if claims.get('sub') != os.environ['EXPECTED_SUBJECT']:
            sys.exit('O subject OIDC nao corresponde ao subject imutavel esperado.')
    print('OIDC do GitHub obtido.')
    # RFC 6749 section 2.3.1: encode components BEFORE composing HTTP Basic.
    secret = os.environ['OCI_CLIENT_SECRET'] if case != 'bad-secret' else 'intentionally-invalid-lab-secret'
    credentials = ':'.join(urllib.parse.quote_plus(x) for x in (os.environ['OCI_CLIENT_ID'], secret))
    basic = base64.b64encode(credentials.encode()).decode()
    print('::add-mask::' + basic, flush=True)
    payload = {'grant_type': 'urn:ietf:params:oauth:grant-type:token-exchange',
        'subject_token_type': 'jwt', 'subject_token': jwt}
    private_key = None
    if kind == 'oauth':
        payload.update(requested_token_type='urn:ietf:params:oauth:token-type:access_token', scope=os.environ['OCI_SCOPE'])
    else:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = private_key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        payload.update(requested_token_type='urn:oci:token-type:oci-upst', public_key=base64.b64encode(public).decode())
    result = request(opener, urllib.request.Request(domain + '/oauth2/v1/token',
        data=urllib.parse.urlencode(payload).encode(), headers={'Authorization': 'Basic ' + basic,
        'Content-Type': 'application/x-www-form-urlencoded'}), 'Troca de token', expect_rejection=case != 'positive')
    if result is None:
        return
    token = result.get('access_token' if kind == 'oauth' else 'token')
    if not isinstance(token, str) or not token:
        sys.exit('Resposta nao contem o tipo de token esperado.')
    print('::add-mask::' + token, flush=True)
    if kind == 'oauth':
        print('Troca JWT por OAuth Access Token concluida.')
        user_id = os.environ['OCI_SERVICE_USER_ID']
        user = request(opener, urllib.request.Request(domain + '/admin/v1/Users/'
            + urllib.parse.quote(user_id, safe='') + '?attributes=id,userName',
            headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/scim+json'}), 'Consulta Users')
        if user.get('id') != user_id:
            sys.exit('A API retornou um usuario diferente do solicitado.')
        print('Identity Domain validado: GetUser retornou HTTP 200.')
        print('Usuario de servico consultado: ID corresponde ao lab.')
    else:
        import oci
        import requests
        import re
        from pathlib import Path
        from urllib.parse import quote
        try:
            # Sanity check only: OCI validates the signed token and request itself.
            claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '==='))
            if claims.get('sub') != os.environ['OCI_SERVICE_USER_OCID']:
                sys.exit('O UPST nao representa o OCID do usuario de servico esperado.')
            signer = oci.auth.signers.SecurityTokenSigner(token, private_key)
            workspace = os.environ['AIDP_WORKSPACE_KEY']
            if not re.fullmatch(r'[A-Za-z0-9_-]+', workspace):
                sys.exit('AIDP_WORKSPACE_KEY invalida.')
            source = Path(os.environ.get('NOTEBOOK_FILE') or 'notebooks/hello.ipynb').resolve(strict=True)
            repo = Path(os.environ['GITHUB_WORKSPACE']).resolve()
            if not source.is_file() or source.suffix != '.ipynb' or not source.is_relative_to(repo):
                sys.exit('Informe um .ipynb versionado neste repositorio.')
            notebook = json.loads(source.read_text(encoding='utf-8'))
            if notebook.get('nbformat') != 4 or not isinstance(notebook.get('cells'), list):
                sys.exit('Notebook invalido.')
            destination = os.environ.get('NOTEBOOK_DESTINATION') or (
                f'oidc-upst-lab-{os.environ["GITHUB_RUN_ID"]}-{os.environ["GITHUB_RUN_ATTEMPT"]}.ipynb')
            if (not re.fullmatch(r'[A-Za-z0-9_./-]+\.ipynb', destination)
                    or destination.startswith('/') or '..' in destination or '//' in destination):
                sys.exit('Destino .ipynb invalido.')
            base = (f'https://aidp.{os.environ["OCI_REGION"]}.oci.oraclecloud.com/20260430/'
                f'aiDataPlatforms/{quote(os.environ["OCI_AIDP_ID"], safe="")}/workspaces')
            listing = requests.get(base, auth=signer, timeout=45)
            if listing.status_code != 200:
                sys.exit('Listar workspaces: HTTP ' + str(listing.status_code) +
                    '; opc-request-id=' + listing.headers.get('opc-request-id', 'indisponivel'))
            url = (base + '/' + quote(workspace, safe='') + '/notebook/api/contents/'
                + quote(destination, safe=''))
            body = {'type': 'notebook', 'format': 'json', 'name': destination.rsplit('/', 1)[-1],
                'path': destination, 'content': notebook}
            response = requests.put(url, json=body, auth=signer, timeout=60)
            if response.status_code not in (200, 201):
                sys.exit('Enviar notebook: HTTP ' + str(response.status_code) +
                    '; opc-request-id=' + response.headers.get('opc-request-id', 'indisponivel'))
            checked = requests.get(url, auth=signer, timeout=45)
            if checked.status_code != 200:
                sys.exit('Consultar notebook: HTTP ' + str(checked.status_code) +
                    '; opc-request-id=' + checked.headers.get('opc-request-id', 'indisponivel'))
            if checked.json().get('path') != destination or checked.json().get('type') != 'notebook':
                sys.exit('AIDP nao confirmou o notebook no destino.')
        except oci.exceptions.ServiceError as error:
            sys.exit(f'AIDP: HTTP {error.status}. Confira policy IAM e workspace RBAC.')
        except (requests.RequestException, OSError, ValueError):
            sys.exit('UPST invalido ou falha ao acessar AIDP. Detalhes omitidos.')
        print('Troca JWT por UPST concluida.')
        print('Usuario de servico representado: OCID corresponde ao lab.')
        print('AIDP: ListAiDataPlatformWorkspaces retornou HTTP 200.')
        print(f'Notebook confirmado no AIDP: workspace={workspace} path={destination}')


if __name__ == '__main__':
    main()
