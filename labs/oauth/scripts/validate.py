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


SENSITIVE_VALUES = set()


def safe_oauth_error(error):
    # Only error fields are shown. Never dump the response, headers or tokens.
    import re
    def clean(value):
        text = str(value)
        secrets = set(SENSITIVE_VALUES)
        for name in ('OCI_CLIENT_SECRET', 'ACTIONS_ID_TOKEN_REQUEST_TOKEN'):
            value = os.environ.get(name)
            if value:
                secrets.update((value, urllib.parse.quote_plus(value)))
        for value in sorted(secrets, key=len, reverse=True):
            if value:
                text = text.replace(value, '[redigido]')
        text = re.sub(r'(?i)\b(?:Basic|Bearer)\s+[A-Za-z0-9_+/=.-]+', '[autorizacao redigida]', text)
        text = re.sub(r'\b[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b', '[JWT redigido]', text)
        text = re.sub(r'''(?i)(["']?(?:client[_-]?secret|access[_-]?token|refresh[_-]?token|subject[_-]?token|password)["']?\s*[:=]\s*)["']?[^\s,;]+''', r'\1[redigido]', text)
        text = re.sub(r'[\x00-\x1f\x7f]', ' ', text)
        return text[:700]
    lines = []
    code = ''
    try:
        body = json.loads(error.read(16384))
    except Exception:
        body = None
    if isinstance(body, dict):
        if isinstance(body.get('error'), str):
            code = body['error']
            lines.append('Codigo OAuth: ' + clean(code))
        if isinstance(body.get('error_description'), str):
            lines.append('Descricao OAuth: ' + clean(body['error_description']))
    headers = error.headers or {}
    request_id = headers.get('opc-request-id')
    if isinstance(request_id, str) and re.fullmatch(r'[A-Za-z0-9_./:-]{1,300}', request_id):
        lines.append('Request ID: ' + request_id)
    hints = {
        'invalid_client': 'Confira Client ID, Client Secret e app ativo no dominio selecionado; esse codigo indica falha na autenticacao do aplicativo.',
        'invalid_grant': 'Confira issuer, assinatura, validade do JWT, audience e regra de impersonacao da trust.',
        'invalid_scope': 'Confira OCI_SCOPE e os privilegios concedidos ao principal de destino.',
        'unauthorized_client': 'Confira se o aplicativo esta autorizado para essa troca e listado em oauthClients da trust.',
        'invalid_request': 'Confira os parametros exigidos pela troca de token.',
    }
    if code in hints:
        lines.append('Como corrigir: ' + hints[code])
    return '\n'.join(lines) if lines else 'A resposta nao contem campos OAuth reconhecidos; corpo bruto omitido.'


def request(opener, req, stage, expect_rejection=False):
    try:
        with opener.open(req, timeout=45) as response:
            body = json.load(response)
    except urllib.error.HTTPError as error:
        if expect_rejection and error.code in (400, 401, 403):
            print(f'Teste negativo aprovado: {stage} rejeitado com HTTP {error.code}.')
            return None
        sys.exit(f'{stage}: HTTP {error.code}.\n' + safe_oauth_error(error))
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
    required += ['OCI_SCOPE'] if kind == 'oauth' else ['OCI_REGION', 'OCI_NAMESPACE', 'OCI_BUCKET', 'OCI_SERVICE_USER_OCID']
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
    SENSITIVE_VALUES.add(jwt)
    print('::add-mask::' + jwt, flush=True)
    print('OIDC do GitHub obtido.')
    # The JWT itself remains masked. `sub` is a public routing claim and is
    # printed solely to diagnose the trust rule that maps it to a service user.
    try:
        payload_part = jwt.split('.')[1]
        payload_part += '=' * (-len(payload_part) % 4)
        oidc_claims = json.loads(base64.urlsafe_b64decode(payload_part.encode()))
        subject = oidc_claims.get('sub')
        if isinstance(subject, str) and subject and '\n' not in subject and '\r' not in subject:
            print('GitHub OIDC sub: ' + subject[:500])
        else:
            print('GitHub OIDC sub indisponivel para diagnostico.')
    except Exception:
        print('GitHub OIDC sub indisponivel para diagnostico.')
    # RFC 6749 section 2.3.1: encode components BEFORE composing HTTP Basic.
    secret = os.environ['OCI_CLIENT_SECRET'] if case != 'bad-secret' else 'intentionally-invalid-lab-secret'
    credentials = ':'.join(urllib.parse.quote_plus(x) for x in (os.environ['OCI_CLIENT_ID'], secret))
    basic = base64.b64encode(credentials.encode()).decode()
    SENSITIVE_VALUES.add(basic)
    SENSITIVE_VALUES.add(credentials)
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
    SENSITIVE_VALUES.add(token)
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
        try:
            # Sanity check only: OCI validates the signed token and request itself.
            claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '==='))
            if claims.get('sub') != os.environ['OCI_SERVICE_USER_OCID']:
                sys.exit('O UPST nao representa o OCID do usuario de servico esperado.')
            signer = oci.auth.signers.SecurityTokenSigner(token, private_key)
            client = oci.object_storage.ObjectStorageClient(config={'region': os.environ['OCI_REGION']}, signer=signer, timeout=(10, 45))
            response = client.list_objects(namespace_name=os.environ['OCI_NAMESPACE'], bucket_name=os.environ['OCI_BUCKET'], limit=10)
        except oci.exceptions.ServiceError as error:
            sys.exit(f'ListObjects: HTTP {error.status}. Confira a policy, o grupo e a propagacao IAM.')
        except Exception:
            sys.exit('UPST invalido ou falha ao acessar Object Storage. Detalhes omitidos.')
        print('Troca JWT por UPST concluida.')
        print('Usuario de servico representado: OCID corresponde ao lab.')
        print('Acesso OCI validado: ListObjects retornou HTTP ' + str(response.status))
        print('Objetos nesta pagina: ' + str(len(response.data.objects)))


if __name__ == '__main__':
    main()
