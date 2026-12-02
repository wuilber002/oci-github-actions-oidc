"""Local administration through OCI CLI and GitHub CLI. Never run in Actions."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
os.umask(0o077)
KIND = json.loads((ROOT / 'config/lab.json').read_text())['kind']
PREFIX = KIND.upper() + '_'
MODE = sys.argv[1] if len(sys.argv) > 1 else 'plan'
ACTION = sys.argv[2] if len(sys.argv) > 2 else 'configure'
STATE = Path('.state/resources.json')
CONTEXT = Path('.generated/context.json')
SCHEMA = 'urn:ietf:params:scim:schemas:oracle:idcs:'
ISSUER = 'https://token.actions.githubusercontent.com'
STEP = 'validar configuracao'


def fail(message):
    raise RuntimeError(message)


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, indent=2) + '\n')
    temp.replace(path)


SENSITIVE_VALUES = set()


def remember_secret(value):
    if isinstance(value, str) and value:
        SENSITIVE_VALUES.add(value)


def safe_error_text(value):
    text = str(value)
    for name in ('OCI_CLI_KEY_CONTENT', 'OCI_CLI_PASSPHRASE', 'OCI_CLIENT_SECRET',
                 'OCI_RESOURCE_PRINCIPAL_RPST', 'GH_TOKEN', 'GITHUB_TOKEN'):
        secret = os.environ.get(name, '')
        if secret:
            text = text.replace(secret, '[redigido]')
    for secret in SENSITIVE_VALUES:
        text = text.replace(secret, '[redigido]')
    text = re.sub(r'-----BEGIN [^-]+-----.*?-----END [^-]+-----', '[chave redigida]', text, flags=re.S)
    text = re.sub(r'(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9_+/=.-]+', '[autorizacao redigida]', text)
    text = re.sub(r'\b[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b', '[token redigido]', text)
    text = re.sub(r'''(?i)(["']?(?:client[_-]?secret|access[_-]?token|password|private[_-]?key|key[_-]?content|token)["']?\s*[:=]\s*)["']?[^\s,;]+''', r'\1[redigido]', text)
    text = re.sub(r'\b(?:gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,})\b', '[token GitHub redigido]', text)
    text = re.sub(r'(?i)(https?://)[^/@\s]+@', r'\1[credenciais redigidas]@', text)
    text = re.sub(r'[\x00-\x1f\x7f]', ' ', text)
    return text[:700]


def github_error_details(stderr):
    # Only conventional error lines are surfaced; debug headers and arbitrary
    # stderr remain hidden. Tokens and proxy URL credentials are sanitized.
    messages = []
    for line in stderr.splitlines():
        if re.search(r'(?i)authorization\s*:|(?:set-)?cookie\s*:', line):
            continue
        if re.search(r'(?i)^gh:|HTTP\s+[1-5][0-9]{2}|error connecting|dial tcp|TLS handshake|certificate|could not resolve|no such host|connection refused|connection reset|i/o timeout|context deadline|^To get started|gh auth login', line):
            messages.append(safe_error_text(line))
        if len(messages) == 3:
            break
    if not messages:
        messages.append('Detalhe do gh nao reconhecido com seguranca; execute gh auth status e a consulta gh api no mesmo terminal.')
    if re.search(r'(?i)HTTP\s+401|bad credentials|authentication', stderr):
        messages.append('Como corrigir: confira gh auth status no mesmo terminal; GH_TOKEN ou GITHUB_TOKEN exportados podem substituir o login salvo.')
    elif re.search(r'(?i)HTTP\s+403|rate limit', stderr):
        messages.append('Como corrigir: confira permissoes, SSO e eventual limite de consultas da conta/token.')
    elif re.search(r'(?i)HTTP\s+404', stderr):
        messages.append('Como corrigir: confira o nome do repositorio e se a conta/token desse terminal acessa o repositorio privado.')
    elif re.search(r'(?i)connecting|dial tcp|timeout|certificate|resolve|no such host|refused|reset|TLS', stderr):
        messages.append('Como corrigir: confira a conexao, DNS, proxy e certificados do terminal; repita a consulta antes de retomar apply.')
    active = [name for name in ('GH_TOKEN','GITHUB_TOKEN','GH_HOST') if os.environ.get(name)]
    if active:
        messages.append('Variaveis GitHub exportadas: ' + ', '.join(active) + ' (valores omitidos).')
    return '\n'.join(messages)


def oci_error_details(stderr):
    # Parse only structured error fields. Never print raw CLI output, response
    # headers, credentials, complete request payloads or successful responses.
    decoder = json.JSONDecoder()
    info = None
    for match in re.finditer(r'\{', stderr):
        try:
            candidate, _ = decoder.raw_decode(stderr[match.start():])
        except ValueError:
            continue
        if isinstance(candidate, dict) and any(k in candidate for k in ('status', 'code', 'message', 'detail')):
            info = candidate
            break
    if info is None:
        match = re.search(r'^Error:\s*((?:Missing option|No such option|No such command)[^\r\n]*)', stderr, re.M)
        return 'Validacao do CLI: ' + safe_error_text(match.group(1)) if match else 'O CLI nao retornou um erro estruturado reconhecido; detalhes brutos foram omitidos.'
    parts = []
    status = str(info.get('status', ''))
    if re.fullmatch(r'[1-5][0-9]{2}', status):
        parts.append('HTTP ' + status)
    code = info.get('code')
    if isinstance(code, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', code):
        parts.append('codigo ' + code)
    message = info.get('message') or info.get('detail')
    if isinstance(message, str):
        parts.append('Mensagem OCI: ' + safe_error_text(message))
    request_id = info.get('opc-request-id') or info.get('opc_request_id')
    if isinstance(request_id, str) and re.fullmatch(r'[A-Za-z0-9_./:-]{1,300}', request_id):
        parts.append('Request ID: ' + safe_error_text(request_id))
    hints = {
        '400': 'Revise os atributos do JSON gerado e as restricoes informadas pela API.',
        '401': 'Confira a autenticacao OCI herdada ou renove a sessao administrativa.',
        '403': 'Confira as permissoes administrativas no mesmo Identity Domain selecionado.',
        '404': 'Confira o endpoint, o dominio e os IDs registrados antes de retomar.',
        '409': 'Confira se existe um recurso com o mesmo nome; nao recrie nem adote recursos automaticamente.',
    }
    if status in hints:
        parts.append('Como corrigir: ' + hints[status])
    return '\n'.join(parts)


def call(program, args, payload=None, parse=True):
    # All secrets travel through memory/stdin, never through argv or command logs.
    options = {}
    if program == 'oci' and 'raw-request' in args:
        # --target-uri already selects the endpoint; raw-request rejects an
        # inherited global endpoint. Authentication variables remain untouched.
        options['env'] = dict(os.environ)
        options['env'].pop('OCI_CLI_ENDPOINT', None)
    result = subprocess.run([program] + list(args), input=payload, text=True, capture_output=True, **options)
    if result.returncode:
        details = oci_error_details(result.stderr) if program == 'oci' else github_error_details(result.stderr)
        fail(f'{program} falhou na etapa {STEP}.\n' + details + '\nPreserve .state e corrija a causa antes de repetir o comando.')
    if not parse:
        return result.stdout
    try:
        return json.loads(result.stdout) if result.stdout.strip() else {}
    except ValueError:
        fail(f'{program} retornou JSON invalido na etapa {STEP}.')


def oci(*args):
    options = ['--output', 'json']
    if E['OCI_ADMIN_PROFILE'] != 'inherit':
        options += ['--profile', E['OCI_ADMIN_PROFILE']]
    if E['OCI_ADMIN_AUTH'] != 'inherit':
        options += ['--auth', E['OCI_ADMIN_AUTH']]
    return call('oci', options + list(args))


def domain(resource, action, *args):
    return oci('identity-domains', resource, action, '--endpoint', E['OCI_DOMAIN_URL'], *args)


def resources(response):
    data = response.get('data', {})
    return data.get('resources', data.get('Resources', []))


def field(obj, camel, kebab=None):
    return obj.get(camel, obj.get(kebab or camel, ''))


def save(key, value):
    S[key] = value
    write(STATE, S)


def template(name, content):
    write(Path('.generated') / (name + '.json'), content)


def scim_request(collection, method, filename=None, resource_id=None):
    uri = E['OCI_DOMAIN_URL'] + '/admin/v1/' + collection
    if resource_id:
        uri += '/' + resource_id
    options = ['--no-retry', 'raw-request', '--http-method', method, '--target-uri', uri,
        '--request-headers', json.dumps({'Content-Type': 'application/scim+json', 'Accept': 'application/scim+json'})]
    if filename:
        options += ['--request-body', 'file://.generated/' + filename + '.json']
    response = oci(*options)
    status_match = re.match(r'([1-5][0-9]{2})\b', str(response.get('status', '')))
    status = int(status_match.group(1)) if status_match else 0
    body = response.get('data')
    if status not in (200, 201):
        data = body if isinstance(body, dict) else {}
        headers = {str(k).lower(): v for k,v in response.get('headers', {}).items()}
        error = {'status': status, 'code': data.get('scimType') or data.get('code'),
            'detail': data.get('detail') or data.get('message') or 'A API SCIM nao retornou detalhe estruturado.',
            'opc-request-id': headers.get('opc-request-id') or data.get('opc-request-id')}
        fail('A chamada SCIM de ' + collection + ' falhou.\n' + oci_error_details(json.dumps(error)) + '\nPreserve .state e corrija a causa antes de repetir apply.')
    if not isinstance(body, dict) or not body.get('id'):
        fail('A API de ' + collection + ' retornou sucesso sem ID reconhecivel. Confira o recurso pelo nome e reconcilie o estado antes de repetir a criacao.')
    return body


def create(key, resource, filename):
    global STEP
    STEP = 'criar ' + resource
    if resource == 'user' and KIND == 'oauth':
        if key not in S:
            data = scim_request('Users', 'POST', filename=filename)
            save(key, data['id'])
        else:
            data = scim_request('Users', 'GET', resource_id=S[key])
        if data.get(SCHEMA + 'extension:user:User', {}).get('serviceUser') is not True:
            fail('A API nao confirmou serviceUser=true. O ID foi salvo para permitir limpeza; nenhum papel administrativo sera concedido. Confira a disponibilidade da funcao no dominio.')
        return data
    if resource == 'identity-propagation-trust' and KIND == 'oauth':
        if key not in S:
            data = scim_request('IdentityPropagationTrusts', 'POST', filename=filename)
            save(key, data['id'])
        else:
            data = scim_request('IdentityPropagationTrusts', 'PUT', filename=filename, resource_id=S[key])
        return data
    if key not in S:
        data = domain(resource, 'create', '--from-json', f'file://.generated/{filename}.json')['data']
        save(key, data['id'])  # Record before reading any other field, so a retry never creates twice.
        return data
    args = ['--' + resource + '-id', S[key]]
    if resource == 'app':
        args += ['--attributes', 'id,name,displayName,clientSecret']
    return domain(resource, 'get', *args)['data']


def validate():
    required = ['GITHUB_REPOSITORY', 'GITHUB_BRANCH', 'OCI_DOMAIN_URL', 'OCI_ADMIN_PROFILE',
        'OCI_ADMIN_AUTH', 'OCI_APP_NAME', 'OCI_TRUST_NAME', 'OCI_SERVICE_USER', 'OIDC_AUDIENCE']
    if KIND == 'upst':
        required += ['OCI_REGION', 'OCI_IAM_REGION', 'OCI_COMPARTMENT_OCID', 'OCI_NAMESPACE',
            'OCI_BUCKET', 'OCI_GROUP_NAME', 'OCI_POLICY_NAME']
    else:
        required += ['OCI_SCOPE']
    env = {k: os.environ.get(k, '') for k in required}
    for key, value in env.items():
        if not value or 'SUBSTITUA' in value or value == 'example-owner/example-repo' or value.startswith('https://idcs-example.'):
            fail(f'Preencha {key} em config/lab.env; ainda esta vazio ou com valor de exemplo. Consulte config/lab.env.example.')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', env['GITHUB_REPOSITORY']) or env['GITHUB_REPOSITORY'].endswith('.git'):
        fail('GITHUB_REPOSITORY invalido em config/lab.env. Use dono/repositorio, sem URL nem .git. Exemplo: seu-usuario/oci-oauth-lab.')
    env['OCI_DOMAIN_URL'] = env['OCI_DOMAIN_URL'].rstrip('/')
    if not re.fullmatch(r'https://[A-Za-z0-9-]+\.identity\.oraclecloud\.com(?::443)?', env['OCI_DOMAIN_URL']):
        fail('OCI_DOMAIN_URL invalida. Use a URL HTTPS do Identity Domain comercial, sem caminho e com porta 443 opcional.')
    for key in ['OCI_APP_NAME', 'OCI_TRUST_NAME', 'OCI_SERVICE_USER', 'OIDC_AUDIENCE'] + (['OCI_GROUP_NAME', 'OCI_POLICY_NAME', 'OCI_BUCKET'] if KIND == 'upst' else []):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', env[key]):
            fail(f'{key} invalido. Neste lab use letras, numeros, ponto, hifen ou sublinhado; sem espacos.')
    branch = subprocess.run(['git', 'check-ref-format', '--branch', env['GITHUB_BRANCH']], capture_output=True)
    if branch.returncode or env['GITHUB_BRANCH'].startswith('refs/'):
        fail('GITHUB_BRANCH invalida. Use o nome curto, por exemplo main.')
    if KIND == 'oauth' and env['OCI_SCOPE'] != 'urn:opc:idm:__myscopes__':
        fail('Este lab testa a API Users: mantenha OCI_SCOPE=urn:opc:idm:__myscopes__.')
    if KIND == 'upst' and not re.fullmatch(r'ocid1\.compartment\.[A-Za-z0-9.]+', env['OCI_COMPARTMENT_OCID']):
        fail('OCI_COMPARTMENT_OCID invalido. Copie o OCID do compartment do bucket.')
    return env


def configure():
    global STEP, S
    STEP = 'consultar repositorio e dominio'
    repo = call('gh', ['api', 'repos/' + E['GITHUB_REPOSITORY']])
    if repo.get('permissions', {}).get('admin') is not True:
        fail('A conta gh precisa ser administradora do repositorio indicado em GITHUB_REPOSITORY.')
    oidc_subject = call('gh', ['api', 'repos/' + E['GITHUB_REPOSITORY'] + '/actions/oidc/customization/sub'])
    if oidc_subject.get('use_default') is not True:
        fail('O repositorio usa uma personalizacao de subject OIDC. Este lab exige o subject padrao do GitHub; restaure use_default=true antes de configurar a trust.')
    subject_prefix = oidc_subject.get('sub_claim_prefix')
    if not isinstance(subject_prefix, str) or not re.fullmatch(r'repo:[A-Za-z0-9_.@/-]+', subject_prefix):
        fail('GitHub nao retornou um sub_claim_prefix padrao reconhecivel. Confira a configuracao OIDC do repositorio e preserve .state.')
    C = dict(E, kind=KIND, repository_id=str(repo['id']))
    digest = hashlib.sha256(json.dumps(C, sort_keys=True).encode()).hexdigest()
    if S.get('cleanup_started') or S.get('cleanup_complete'):
        fail('Este estado esta em limpeza ou foi limpo. Termine a limpeza e use outra copia para um novo lab.')
    if S.get('fingerprint') and S['fingerprint'] != digest:
        fail('O estado pertence a outra configuracao. Restaure config/lab.env ou use outra pasta.')
    C['fingerprint'] = digest
    if MODE == 'apply':
        write(CONTEXT, C)
        save('fingerprint', digest)
    trusts = resources(domain('identity-propagation-trust', 'list', '--filter', f'issuer eq "{ISSUER}"', '--all'))
    if any(t['id'] != S.get('trust_id') for t in trusts):
        fail('Ja existe outra trust do GitHub neste dominio. Limpe o lab anterior ou use outro Identity Domain; nenhuma trust existente sera alterada.')
    for key, collection, attr, value in [('app_id', 'apps', 'displayName', E['OCI_APP_NAME']),
            ('user_id', 'users', 'userName', E['OCI_SERVICE_USER'])] + (
            [('group_id', 'groups', 'displayName', E['OCI_GROUP_NAME'])] if KIND == 'upst' else []):
        matches = resources(domain(collection, 'list', '--filter', f'{attr} eq "{value}"', '--all'))
        if any(m['id'] != S.get(key) for m in matches):
            fail(f'Nome ja utilizado em {collection}: {value}. Escolha outro nome em config/lab.env; recursos existentes nao sao adotados.')
    if KIND == 'upst':
        STEP = 'conferir bucket e home region'
        regions = oci('iam', 'region-subscription', 'list', '--region', E['OCI_REGION'], '--all')['data']
        if not any(r['region-name'] == E['OCI_IAM_REGION'] and r['is-home-region'] for r in regions):
            fail('OCI_IAM_REGION deve ser a home region da tenancy. Consulte iam region-subscription list.')
        bucket = oci('os', 'bucket', 'get', '--region', E['OCI_REGION'], '--namespace-name', E['OCI_NAMESPACE'], '--bucket-name', E['OCI_BUCKET'])['data']
        if bucket['compartment-id'] != E['OCI_COMPARTMENT_OCID']:
            fail('O bucket pertence a outro compartment. Corrija OCI_COMPARTMENT_OCID em config/lab.env.')
        policies = oci('iam', 'policy', 'list', '--region', E['OCI_IAM_REGION'], '--compartment-id', E['OCI_COMPARTMENT_OCID'], '--all')['data']
        if any(p['name'] == E['OCI_POLICY_NAME'] and p['id'] != S.get('policy_id') for p in policies):
            fail('OCI_POLICY_NAME ja existe. Use outro nome; a policy existente nao sera alterada.')
    else:
        roles = resources(domain('app-roles', 'list', '--filter', 'displayName eq "User Administrator"', '--all'))
        roles = [r for r in roles if field(r, 'adminRole', 'admin-role') is True]
        if len(roles) != 1:
            fail('Nao foi possivel identificar unicamente a AppRole administrativa User Administrator. Confira o catalogo app-roles do dominio.')
        C['role_id'], C['role_app'] = roles[0]['id'], roles[0]['app']['value']
    app = json.loads(Path('config/app.json').read_text())
    app['displayName'] = E['OCI_APP_NAME']
    template('app', app)
    template('user', {'schemas': ['urn:ietf:params:scim:schemas:core:2.0:User'],
        'userName': E['OCI_SERVICE_USER'], SCHEMA + 'extension:user:User': {'serviceUser': True}})
    workflow = E['GITHUB_REPOSITORY'] + '/.github/workflows/oci-' + KIND + '-integration.yml@refs/heads/' + E['GITHUB_BRANCH']
    subject = subject_prefix + ':ref:refs/heads/' + E['GITHUB_BRANCH']
    trust = json.loads(Path('config/trust.json').read_text())
    trust.update(name=E['OCI_TRUST_NAME'], oauthClients=[S.get('client_id', 'CLIENT_ID_APOS_CRIAR_APP')],
        clientClaimName='sub', clientClaimValues=[subject],
        subjectClaimName='sub',
        impersonationServiceUsers=[{'rule': 'sub eq ' + subject, 'value': S.get('user_id', 'ID_APOS_CRIAR_USUARIO')}],
        claimValidations=[{'name': k, 'value': v} for k, v in {'aud': E['OIDC_AUDIENCE'],
            'repository': E['GITHUB_REPOSITORY'], 'repository_id': str(repo['id']),
            'ref': 'refs/heads/' + E['GITHUB_BRANCH'], 'workflow_ref': workflow}.items()])
    if KIND == 'oauth':
        # OAuth user impersonation uses the documented client claim and rule.
        # Do not assume RPST claimValidations apply to a User trust.
        trust.pop('claimValidations', None)
        trust['clientClaimName'] = 'aud'
        trust['clientClaimValues'] = [E['OIDC_AUDIENCE']]
    template('trust', trust)
    if KIND == 'oauth':
        template('grant', {'schemas': [SCHEMA + 'Grant'], 'app': {'value': C['role_app']},
            'entitlement': {'attributeName': 'appRoles', 'attributeValue': C['role_id']},
            'grantee': {'value': S.get('user_id', 'ID_APOS_CRIAR_USUARIO'), 'type': 'User'},
            'grantMechanism': 'ADMINISTRATOR_TO_USER'})
    if KIND == 'upst':
        template('group', {'schemas': ['urn:ietf:params:scim:schemas:core:2.0:Group'], 'displayName': E['OCI_GROUP_NAME'],
            'members': [{'value': S.get('user_id', 'ID_APOS_CRIAR_USUARIO'), 'type': 'User'}]})
        template('policy', {'name': E['OCI_POLICY_NAME'], 'compartmentId': E['OCI_COMPARTMENT_OCID'],
            'description': 'UPST lab: list objects in a single bucket', 'statements': [
                'Allow group id ' + S.get('group_ocid', 'OCID_APOS_CRIAR_GRUPO') + ' to inspect objects in compartment id '
                + E['OCI_COMPARTMENT_OCID'] + " where target.bucket.name = '" + E['OCI_BUCKET'] + "'"]})
    if MODE == 'plan':
        print('Plan concluido. Revise .generated/app.json, user.json, trust.json' + (', group.json e policy.json.' if KIND == 'upst' else '.'))
        print('Nenhum recurso criado. Para implantar: bash scripts/configure.sh apply')
        return
    data = create('app_id', 'app', 'app')
    client_id = data['name']
    secret = field(data, 'clientSecret', 'client-secret')
    if not isinstance(secret, str) or len(secret) <= 8 or '*' in secret:
        data = domain('app', 'get', '--app-id', S['app_id'], '--attributes', 'id,name,clientSecret')['data']
        secret = field(data, 'clientSecret', 'client-secret')
    if not isinstance(secret, str) or len(secret) <= 8 or '*' in secret:
        fail('Client Secret nao retornado. Confira permissoes no dominio. Preserve .state para retomar.')
    remember_secret(secret)
    save('client_id', client_id)
    STEP = 'ativar aplicativo'
    domain('app-status-changer', 'put', '--app-status-changer-id', S['app_id'], '--active', 'true',
        '--schemas', json.dumps([SCHEMA + 'AppStatusChanger']), '--force')
    user = create('user_id', 'user', 'user')
    if KIND == 'upst':
        save('user_ocid', user['ocid'])
    if KIND == 'oauth':
        template('grant', {'schemas': [SCHEMA + 'Grant'], 'app': {'value': C['role_app']},
            'entitlement': {'attributeName': 'appRoles', 'attributeValue': C['role_id']},
            'grantee': {'value': S['user_id'], 'type': 'User'}, 'grantMechanism': 'ADMINISTRATOR_TO_USER'})
        create('grant_id', 'grant', 'grant')
        save('role_id', C['role_id'])
    else:
        group = json.loads(Path('.generated/group.json').read_text())
        group['members'][0]['value'] = S['user_id']
        template('group', group)
        data = create('group_id', 'group', 'group')
        save('group_ocid', data['ocid'])
        policy = json.loads(Path('.generated/policy.json').read_text())
        policy['statements'][0] = policy['statements'][0].replace('OCID_APOS_CRIAR_GRUPO', S['group_ocid'])
        template('policy', policy)
        if 'policy_id' not in S:
            STEP = 'criar policy restrita ao bucket'
            result = oci('iam', 'policy', 'create', '--region', E['OCI_IAM_REGION'], '--from-json', 'file://.generated/policy.json')
            save('policy_id', result['data']['id'])
    trust['oauthClients'] = [client_id]
    trust['impersonationServiceUsers'][0]['value'] = S['user_id']
    template('trust', trust)
    create('trust_id', 'identity-propagation-trust', 'trust')
    # Record names BEFORE configuring GitHub, so partial uploads can be cleaned.
    values = {'CLIENT_ID': client_id, 'DOMAIN_URL': E['OCI_DOMAIN_URL'], 'EXPECTED_REPOSITORY': E['GITHUB_REPOSITORY'],
        'EXPECTED_BRANCH': E['GITHUB_BRANCH'], 'AUDIENCE': E['OIDC_AUDIENCE'], 'SERVICE_USER_ID': S['user_id']}
    if KIND == 'upst':
        values.update(REGION=E['OCI_REGION'], NAMESPACE=E['OCI_NAMESPACE'], BUCKET=E['OCI_BUCKET'], SERVICE_USER_OCID=S['user_ocid'])
    else:
        values['SCOPE'] = E['OCI_SCOPE']
    names = [PREFIX + k for k in values]
    STEP = 'configurar GitHub Variables e Secret'
    if not S.get('github_started'):
        existing_vars = call('gh', ['variable', 'list', '--repo', E['GITHUB_REPOSITORY'], '--json', 'name'])
        existing_secrets = call('gh', ['secret', 'list', '--repo', E['GITHUB_REPOSITORY'], '--json', 'name'])
        if set(names + [PREFIX + 'CLIENT_SECRET']) & {i['name'] for i in existing_vars + existing_secrets}:
            fail('Ja existem variaveis/secrets com prefixo ' + PREFIX + '. Use um repositorio dedicado ou remova-os manualmente antes de continuar.')
    save('github_variables', names)
    save('github_started', True)
    for k, v in values.items():
        call('gh', ['variable', 'set', PREFIX + k, '--repo', E['GITHUB_REPOSITORY'], '--body', v], parse=False)
    call('gh', ['secret', 'set', PREFIX + 'CLIENT_SECRET', '--repo', E['GITHUB_REPOSITORY']], payload=secret, parse=False)
    print('Configuracao concluida. Execute o workflow manual conforme README. IDs em .state/resources.json.')


def cleanup():
    global STEP
    if not STATE.exists() or not CONTEXT.exists() or not S.get('fingerprint'):
        fail('Limpeza requer a pasta original do apply, com .state e .generated preservados.')
    C = json.loads(CONTEXT.read_text())
    stored = {k: C[k] for k in E}
    if stored != E or C.get('fingerprint') != S['fingerprint']:
        fail('config/lab.env ou contexto nao corresponde ao apply original. Restaure a configuracao; nenhum recurso sera removido.')
    base = {k: v for k, v in C.items() if k != 'fingerprint'}
    if hashlib.sha256(json.dumps(base, sort_keys=True).encode()).hexdigest() != S['fingerprint']:
        fail('O contexto foi alterado. Restaure a copia original antes de limpar.')
    if S.get('cleanup_complete'):
        print('Limpeza ja concluida.')
        return
    # Check names and IDs before any deletion; record completed steps to resume.
    checks = [('app_id', 'app', 'displayName', 'display-name', E['OCI_APP_NAME']),
        ('user_id', 'user', 'userName', 'user-name', E['OCI_SERVICE_USER']),
        ('trust_id', 'identity-propagation-trust', 'name', 'name', E['OCI_TRUST_NAME'])]
    if KIND == 'upst':
        checks += [('group_id', 'group', 'displayName', 'display-name', E['OCI_GROUP_NAME'])]
    for key, resource, camel, kebab, expected in checks:
        if key in S and not S.get(key + '_deleted'):
            STEP = 'conferir ' + resource + ' antes da limpeza'
            args = ['--' + resource + '-id', S[key]]
            if resource == 'app':
                args += ['--attributes', 'id,name,displayName']
            data = domain(resource, 'get', *args)['data']
            if data['id'] != S[key] or field(data, camel, kebab) != expected:
                fail('Recurso nao corresponde ao estado salvo: ' + resource)
    if S.get('policy_id') and not S.get('policy_id_deleted'):
        data = oci('iam', 'policy', 'get', '--region', E['OCI_IAM_REGION'], '--policy-id', S['policy_id'])['data']
        if data['name'] != E['OCI_POLICY_NAME'] or data['compartment-id'] != E['OCI_COMPARTMENT_OCID']:
            fail('Policy nao corresponde ao estado salvo.')
    if S.get('grant_id') and not S.get('grant_id_deleted'):
        data = domain('grant', 'get', '--grant-id', S['grant_id'])['data']
        if data.get('grantee', {}).get('value') != S.get('user_id'):
            fail('Grant nao pertence ao usuario de servico registrado.')
    print(json.dumps({k: v for k, v in S.items() if k.endswith('_id') or k == 'github_variables'}, indent=2))
    print('Preservados: Identity Domain, bucket, objetos, compartment e repositorio remoto.')
    if MODE == 'plan':
        print('Plan concluido. Nenhuma exclusao. Execute bash scripts/cleanup.sh apply para remover a integracao.')
        return
    save('cleanup_started', True)
    STEP = 'desabilitar workflow'
    if not S.get('workflow_disabled'):
        workflows = call('gh', ['workflow', 'list', '--repo', E['GITHUB_REPOSITORY'], '--all', '--json', 'id,path'])
        for w in workflows:
            if w['path'] == '.github/workflows/oci-' + KIND + '-integration.yml':
                call('gh', ['workflow', 'disable', str(w['id']), '--repo', E['GITHUB_REPOSITORY']], parse=False)
        save('workflow_disabled', True)
    if S.get('app_id') and not S.get('app_disabled'):
        STEP = 'desativar app'
        domain('app-status-changer', 'put', '--app-status-changer-id', S['app_id'], '--active', 'false',
            '--schemas', json.dumps([SCHEMA + 'AppStatusChanger']), '--force')
        save('app_disabled', True)
    for key, resource in [('policy_id', 'policy'), ('trust_id', 'identity-propagation-trust'),
            ('grant_id', 'grant'), ('group_id', 'group'), ('user_id', 'user'), ('app_id', 'app')]:
        if key not in S or S.get(key + '_deleted'):
            continue
        STEP = 'excluir ' + resource
        if resource == 'policy':
            oci('iam', 'policy', 'delete', '--region', E['OCI_IAM_REGION'], '--policy-id', S[key], '--force')
        else:
            domain(resource, 'delete', '--' + resource + '-id', S[key], '--force')
        save(key + '_deleted', True)
    if S.get('github_started') and not S.get('github_deleted'):
        STEP = 'remover variaveis e secret do GitHub'
        existing = call('gh', ['variable', 'list', '--repo', E['GITHUB_REPOSITORY'], '--json', 'name'])
        names = {i['name'] for i in existing}
        for name in S.get('github_variables', []):
            if name in names:
                call('gh', ['variable', 'delete', name, '--repo', E['GITHUB_REPOSITORY']], parse=False)
        secrets = call('gh', ['secret', 'list', '--repo', E['GITHUB_REPOSITORY'], '--json', 'name'])
        if any(i['name'] == PREFIX + 'CLIENT_SECRET' for i in secrets):
            call('gh', ['secret', 'delete', PREFIX + 'CLIENT_SECRET', '--repo', E['GITHUB_REPOSITORY']], parse=False)
        save('github_deleted', True)
    save('cleanup_complete', True)
    print('Limpeza concluida. Todos os recursos registrados do lab foram removidos; workflow desabilitado.')


def main():
    global E, S
    if MODE not in ('check', 'plan', 'apply') or ACTION not in ('configure', 'cleanup'):
        fail('Uso: bash scripts/configure.sh [check|plan|apply] ou bash scripts/cleanup.sh [plan|apply]')
    for command in ('oci', 'gh', 'git'):
        if not shutil.which(command):
            fail(f'Comando {command} ausente. Instale no Linux/WSL e consulte README.')
    E = validate()
    if MODE == 'check':
        print('Configuracao local valida. Nenhuma chamada OCI ou GitHub.')
        return
    S = json.loads(STATE.read_text()) if STATE.exists() else {}
    (cleanup if ACTION == 'cleanup' else configure)()


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, KeyError, ValueError, OSError) as error:
        # Never include API response bodies or raw CLI output in failures.
        message = str(error) if isinstance(error, RuntimeError) else 'Resposta ou arquivo local inesperado. Revise o estado e as permissoes.'
        sys.exit('ERRO: ' + message + '\nEtapa: ' + STEP + '\nCorrija a causa e repita o comando; nao apague .state para tentar novamente.')
