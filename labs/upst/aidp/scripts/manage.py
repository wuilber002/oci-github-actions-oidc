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
PREFIX = 'AIDP_UPST_'
WORKFLOW = 'oci-aidp-upst.yml'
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


def call(program, args, payload=None, parse=True):
    # All secrets travel through memory/stdin, never through argv or command logs.
    result = subprocess.run([program] + list(args), input=payload, text=True, capture_output=True)
    if result.returncode:
        fail(f'{program} falhou na etapa {STEP}. Confira login, permissoes e a auditoria do servico. '
             'Saida bruta omitida para proteger credenciais. Preserve .state e repita o comando.')
    if not parse:
        return result.stdout
    try:
        return json.loads(result.stdout) if result.stdout.strip() else {}
    except ValueError:
        fail(f'{program} retornou JSON invalido na etapa {STEP}.')


def oci(*args):
    # A session profile must not be overridden by unrelated OCI_CLI_* variables.
    command = ['oci', '--config-file', str(Path.home() / '.oci/config'), '--profile',
        E['OCI_ADMIN_PROFILE'], '--auth', E['OCI_ADMIN_AUTH'], '--output', 'json', *args]
    overrides = {k: v for k, v in os.environ.items() if not k.startswith('OCI_CLI_')}
    result = subprocess.run(command, text=True, capture_output=True, env=overrides)
    if result.returncode:
        fail(f'oci falhou na etapa {STEP}. Confira profile, permissoes e Request ID na auditoria. '
             'Saida bruta omitida para proteger credenciais; preserve .state.')
    try:
        return json.loads(result.stdout)
    except ValueError:
        fail(f'oci retornou JSON invalido na etapa {STEP}.')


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


def create(key, resource, filename):
    global STEP
    STEP = 'criar ' + resource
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
        required += ['OCI_REGION', 'OCI_IAM_REGION', 'OCI_COMPARTMENT_OCID', 'OCI_AIDP_ID',
            'AIDP_WORKSPACE_KEY', 'OCI_GROUP_NAME', 'OCI_POLICY_NAME']
    else:
        required += ['OCI_SCOPE']
    env = {k: os.environ.get(k, '') for k in required}
    env['OCI_EXISTING_POLICY_OCID'] = os.environ.get('OCI_EXISTING_POLICY_OCID', '')
    for key in required:
        value = env[key]
        if not value or 'SUBSTITUA' in value or 'example' in value:
            fail(f'Preencha {key} em config/lab.env; ainda esta vazio ou com valor de exemplo. Consulte config/lab.env.example.')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', env['GITHUB_REPOSITORY']) or env['GITHUB_REPOSITORY'].endswith('.git'):
        fail('GITHUB_REPOSITORY invalido em config/lab.env. Use dono/repositorio, sem URL nem .git. Exemplo: seu-usuario/oci-oauth-lab.')
    env['OCI_DOMAIN_URL'] = env['OCI_DOMAIN_URL'].rstrip('/')
    if not re.fullmatch(r'https://[A-Za-z0-9-]+\.identity\.oraclecloud\.com(?::443)?', env['OCI_DOMAIN_URL']):
        fail('OCI_DOMAIN_URL invalida. Use a URL HTTPS do Identity Domain comercial, sem caminho e com porta 443 opcional.')
    for key in ['OCI_APP_NAME', 'OCI_TRUST_NAME', 'OCI_SERVICE_USER', 'OIDC_AUDIENCE'] + (['OCI_GROUP_NAME', 'OCI_POLICY_NAME', 'AIDP_WORKSPACE_KEY'] if KIND == 'upst' else []):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', env[key]):
            fail(f'{key} invalido. Neste lab use letras, numeros, ponto, hifen ou sublinhado; sem espacos.')
    branch = subprocess.run(['git', 'check-ref-format', '--branch', env['GITHUB_BRANCH']], capture_output=True)
    if branch.returncode or env['GITHUB_BRANCH'].startswith('refs/'):
        fail('GITHUB_BRANCH invalida. Use o nome curto, por exemplo main.')
    if KIND == 'oauth' and env['OCI_SCOPE'] != 'urn:opc:idm:__myscopes__':
        fail('Este lab testa a API Users: mantenha OCI_SCOPE=urn:opc:idm:__myscopes__.')
    if KIND == 'upst' and not re.fullmatch(r'ocid1\.compartment\.[A-Za-z0-9.]+', env['OCI_COMPARTMENT_OCID']):
        fail('OCI_COMPARTMENT_OCID invalido. Copie o OCID do compartment do AIDP.')
    if KIND == 'upst' and not env['OCI_AIDP_ID'].startswith('ocid1.aidataplatform.'):
        fail('OCI_AIDP_ID invalido. Copie o OCID da instancia AIDP.')
    if env['OCI_EXISTING_POLICY_OCID'] and not re.fullmatch(r'ocid1\.policy\.[A-Za-z0-9.]+', env['OCI_EXISTING_POLICY_OCID']):
        fail('OCI_EXISTING_POLICY_OCID invalido; use o OCID de uma policy do compartment AIDP ou deixe vazio.')
    return env


def configure():
    global STEP, S
    STEP = 'consultar repositorio e dominio'
    repo = call('gh', ['api', 'repos/' + E['GITHUB_REPOSITORY']])
    if repo.get('permissions', {}).get('admin') is not True:
        fail('A conta gh precisa ser administradora do repositorio indicado em GITHUB_REPOSITORY.')
    subject_settings = call('gh', ['api', 'repos/' + E['GITHUB_REPOSITORY'] + '/actions/oidc/customization/sub'])
    prefix = subject_settings.get('sub_claim_prefix', '')
    if (subject_settings.get('use_default') is not True or
            subject_settings.get('use_immutable_subject') is not True or
            not re.fullmatch(r'repo:[A-Za-z0-9_.-]+@[0-9]+/[A-Za-z0-9_.-]+@[0-9]+', prefix)):
        fail('Ative o subject OIDC padrao com IDs imutaveis no GitHub antes do plan. Consulte o README.')
    C = dict(E, kind=KIND, repository_id=str(repo['id']), oidc_subject_prefix=prefix)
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
        STEP = 'conferir AIDP e home region'
        regions = oci('iam', 'region-subscription', 'list', '--region', E['OCI_REGION'], '--all')['data']
        if not any(r['region-name'] == E['OCI_IAM_REGION'] and r['is-home-region'] for r in regions):
            fail('OCI_IAM_REGION deve ser a home region da tenancy. Consulte iam region-subscription list.')
        platform = oci('ai-data-platform', 'ai-data-platform', 'get', '--region', E['OCI_REGION'],
            '--ai-data-platform-id', E['OCI_AIDP_ID'])['data']
        if platform['compartment-id'] != E['OCI_COMPARTMENT_OCID']:
            fail('O AIDP pertence a outro compartment. Corrija OCI_COMPARTMENT_OCID.')
        STEP = 'consultar permissoes do workspace AIDP'
        permission_list_url = ('https://aidp.' + E['OCI_REGION'] + '.oci.oraclecloud.com/20260430/aiDataPlatforms/'
            + E['OCI_AIDP_ID'] + '/workspaces/' + E['AIDP_WORKSPACE_KEY'] + '/permissions')
        permission_list = oci('raw-request', '--http-method', 'GET', '--target-uri', permission_list_url)
        if not isinstance(permission_list.get('data', {}).get('items'), list):
            fail('A API nao retornou as permissoes do workspace; confira a workspace key e o acesso administrativo.')
        if E['OCI_EXISTING_POLICY_OCID']:
            shared = oci('iam', 'policy', 'get', '--region', E['OCI_IAM_REGION'],
                '--policy-id', E['OCI_EXISTING_POLICY_OCID'])['data']
            if shared['compartment-id'] != E['OCI_COMPARTMENT_OCID'] or not isinstance(shared.get('statements'), list):
                fail('A policy compartilhada precisa pertencer ao mesmo compartment do AIDP e ter statements validas.')
        else:
            policies = oci('iam', 'policy', 'list', '--region', E['OCI_IAM_REGION'],
                '--compartment-id', E['OCI_COMPARTMENT_OCID'], '--all')['data']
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
    template('user', {'schemas': ['urn:ietf:params:scim:schemas:core:2.0:User', SCHEMA + 'extension:user:User'],
        'userName': E['OCI_SERVICE_USER'], 'urnietfparamsscimschemasoracleidcsextensionuserUser': {'serviceUser': True}})
    workflow = E['GITHUB_REPOSITORY'] + '/.github/workflows/' + WORKFLOW + '@refs/heads/' + E['GITHUB_BRANCH']
    subject = prefix + ':ref:refs/heads/' + E['GITHUB_BRANCH']
    trust = json.loads(Path('config/trust.json').read_text())
    trust.update(name=E['OCI_TRUST_NAME'], oauthClients=[S.get('client_id', 'CLIENT_ID_APOS_CRIAR_APP')],
        clientClaimName='sub', clientClaimValues=[subject],
        impersonationServiceUsers=[{'rule': 'sub eq "' + subject + '"', 'value': S.get('user_id', 'ID_APOS_CRIAR_USUARIO')}],
        claimValidations=[{'name': k, 'value': v} for k, v in {'aud': E['OIDC_AUDIENCE'],
            'repository': E['GITHUB_REPOSITORY'], 'repository_id': str(repo['id']),
            'ref': 'refs/heads/' + E['GITHUB_BRANCH'], 'workflow_ref': workflow}.items()])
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
            'description': 'UPST lab: use AI Data Platform', 'statements': [
                'Allow group id ' + S.get('group_ocid', 'OCID_APOS_CRIAR_GRUPO') + ' to use ai-data-platforms in compartment id '
                + E['OCI_COMPARTMENT_OCID']]})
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
    save('client_id', client_id)
    STEP = 'ativar aplicativo'
    domain('app-status-changer', 'put', '--app-status-changer-id', S['app_id'], '--active', 'true',
        '--schemas', json.dumps([SCHEMA + 'AppStatusChanger']), '--force')
    user = create('user_id', 'user', 'user')
    if KIND == 'upst':
        save('user_ocid', user['ocid'])
        if not S.get('user_capabilities_disabled'):
            # The UPST comes from impersonation, so this user needs no independent
            # credential or interactive sign-in capability.
            STEP = 'desativar capacidades de credenciais do usuario de servico'
            domain('user-capabilities-changer', 'put',
                '--user-capabilities-changer-id', S['user_id'],
                '--schemas', json.dumps([SCHEMA + 'UserCapabilitiesChanger']),
                '--can-use-api-keys', 'false',
                '--can-use-auth-tokens', 'false',
                '--can-use-console', 'false',
                '--can-use-console-password', 'false',
                '--can-use-customer-secret-keys', 'false',
                '--can-use-db-credentials', 'false',
                '--can-use-o-auth2-client-credentials', 'false',
                '--can-use-smtp-credentials', 'false', '--force')
            save('user_capabilities_disabled', True)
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
            statement = policy['statements'][0]
            if E['OCI_EXISTING_POLICY_OCID']:
                STEP = 'adicionar statement a policy compartilhada'
                current = oci('iam', 'policy', 'get', '--region', E['OCI_IAM_REGION'],
                    '--policy-id', E['OCI_EXISTING_POLICY_OCID'])
                if current['data']['compartment-id'] != E['OCI_COMPARTMENT_OCID']:
                    fail('A policy compartilhada mudou de compartment; nenhuma alteracao foi feita.')
                if statement in current['data']['statements']:
                    fail('A statement do lab ja existe na policy; nao e seguro assumir sua propriedade.')
                etag = current.get('etag')
                if not etag:
                    fail('A policy compartilhada nao retornou ETag para atualizar com seguranca.')
                template('shared-policy-statements', current['data']['statements'] + [statement])
                oci('iam', 'policy', 'update', '--region', E['OCI_IAM_REGION'],
                    '--policy-id', E['OCI_EXISTING_POLICY_OCID'], '--if-match', etag,
                    '--statements', 'file://.generated/shared-policy-statements.json',
                    '--version-date', current['data'].get('version-date') or '', '--force')
                save('policy_mode', 'shared')
                save('policy_statement', statement)
                save('policy_id', E['OCI_EXISTING_POLICY_OCID'])
            else:
                STEP = 'criar policy para AIDP'
                result = oci('iam', 'policy', 'create', '--region', E['OCI_IAM_REGION'],
                    '--from-json', 'file://.generated/policy.json')
                save('policy_mode', 'created')
                save('policy_id', result['data']['id'])
    trust['oauthClients'] = [client_id]
    trust['impersonationServiceUsers'][0]['value'] = S['user_id']
    template('trust', trust)
    create('trust_id', 'identity-propagation-trust', 'trust')
    # Workspace RBAC is independent of OCI IAM. Grant the impersonated user,
    # never the OAuth app or an ephemeral resource principal.
    STEP = 'conceder USER no workspace AIDP'
    permission_url = ('https://aidp.' + E['OCI_REGION'] + '.oci.oraclecloud.com/20260430/aiDataPlatforms/'
        + E['OCI_AIDP_ID'] + '/workspaces/' + E['AIDP_WORKSPACE_KEY'] + '/actions/managePermission')
    if not S.get('workspace_permission_granted'):
        body = {'assignWorkspacePermissionDetails': {'assignees': {'type': 'USER',
            'targets': [S['user_ocid']]}, 'permissions': ['USER']}}
        template('workspace-permission', body)
        oci('raw-request', '--http-method', 'POST', '--target-uri', permission_url,
            '--request-body', 'file://.generated/workspace-permission.json')
        save('workspace_permission_granted', True)
    # Record names BEFORE configuring GitHub, so partial uploads can be cleaned.
    values = {'CLIENT_ID': client_id, 'DOMAIN_URL': E['OCI_DOMAIN_URL'], 'EXPECTED_REPOSITORY': E['GITHUB_REPOSITORY'],
        'EXPECTED_BRANCH': E['GITHUB_BRANCH'], 'EXPECTED_SUBJECT': subject,
        'AUDIENCE': E['OIDC_AUDIENCE'], 'SERVICE_USER_ID': S['user_id']}
    if KIND == 'upst':
        values.update(REGION=E['OCI_REGION'], AIDP_ID=E['OCI_AIDP_ID'],
            WORKSPACE_KEY=E['AIDP_WORKSPACE_KEY'], SERVICE_USER_OCID=S['user_ocid'])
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
        if data['compartment-id'] != E['OCI_COMPARTMENT_OCID']:
            fail('Policy nao corresponde ao estado salvo.')
        if S.get('policy_mode') == 'shared':
            if (S['policy_id'] != E['OCI_EXISTING_POLICY_OCID'] or
                    S.get('policy_statement') not in data.get('statements', [])):
                fail('Statement do lab nao encontrada na policy compartilhada; revise antes da limpeza.')
        elif data['name'] != E['OCI_POLICY_NAME']:
            fail('Policy criada pelo lab nao corresponde ao estado salvo.')
    if S.get('grant_id') and not S.get('grant_id_deleted'):
        data = domain('grant', 'get', '--grant-id', S['grant_id'])['data']
        if data.get('grantee', {}).get('value') != S.get('user_id'):
            fail('Grant nao pertence ao usuario de servico registrado.')
    if S.get('workspace_permission_granted') and not S.get('workspace_permission_revoked'):
        STEP = 'conferir workspace antes da limpeza'
        base = ('https://aidp.' + E['OCI_REGION'] + '.oci.oraclecloud.com/20260430/aiDataPlatforms/'
            + E['OCI_AIDP_ID'] + '/workspaces/' + E['AIDP_WORKSPACE_KEY'])
        permissions = oci('raw-request', '--http-method', 'GET', '--target-uri', base + '/permissions')
        matches = [item for item in permissions.get('data', {}).get('items', [])
            if item.get('granteeType') == 'USER' and item.get('grantee') == S.get('user_ocid')]
        if len(matches) != 1 or 'USER' not in matches[0].get('granteePermissions', []):
            fail('A permissao USER do usuario de servico nao foi encontrada no workspace; revise antes da limpeza.')
    print(json.dumps({k: v for k, v in S.items() if k.endswith('_id') or k == 'github_variables'}, indent=2))
    print('Preservados: Identity Domain, AIDP, workspace, dados, compartment e repositorio remoto.')
    if MODE == 'plan':
        print('Plan concluido. Nenhuma exclusao. Execute bash scripts/cleanup.sh apply para remover a integracao.')
        return
    save('cleanup_started', True)
    STEP = 'desabilitar workflow'
    if not S.get('workflow_disabled'):
        workflows = call('gh', ['workflow', 'list', '--repo', E['GITHUB_REPOSITORY'], '--all', '--json', 'id,path'])
        for w in workflows:
            if w['path'] == '.github/workflows/' + WORKFLOW:
                call('gh', ['workflow', 'disable', str(w['id']), '--repo', E['GITHUB_REPOSITORY']], parse=False)
        save('workflow_disabled', True)
    if S.get('workspace_permission_granted') and not S.get('workspace_permission_revoked'):
        STEP = 'revogar USER no workspace AIDP'
        body = {'revokeWorkspacePermissionDetails': {'assignees': {'type': 'USER',
            'targets': [S['user_ocid']]}, 'permissions': ['USER']}}
        template('workspace-permission-revoke', body)
        url = ('https://aidp.' + E['OCI_REGION'] + '.oci.oraclecloud.com/20260430/aiDataPlatforms/'
            + E['OCI_AIDP_ID'] + '/workspaces/' + E['AIDP_WORKSPACE_KEY'] + '/actions/managePermission')
        oci('raw-request', '--http-method', 'POST', '--target-uri', url,
            '--request-body', 'file://.generated/workspace-permission-revoke.json')
        save('workspace_permission_revoked', True)
    if S.get('policy_mode') == 'shared' and S.get('policy_id') and not S.get('policy_id_deleted'):
        STEP = 'remover statement da policy compartilhada'
        current = oci('iam', 'policy', 'get', '--region', E['OCI_IAM_REGION'],
            '--policy-id', S['policy_id'])
        if (current['data']['compartment-id'] != E['OCI_COMPARTMENT_OCID'] or
                S['policy_statement'] not in current['data'].get('statements', [])):
            fail('Policy compartilhada mudou; limpeza interrompida para preservar outras statements.')
        etag = current.get('etag')
        if not etag:
            fail('Policy compartilhada sem ETag; limpeza interrompida.')
        statements = [s for s in current['data']['statements'] if s != S['policy_statement']]
        template('shared-policy-after-cleanup', statements)
        oci('iam', 'policy', 'update', '--region', E['OCI_IAM_REGION'],
            '--policy-id', S['policy_id'], '--if-match', etag,
            '--statements', 'file://.generated/shared-policy-after-cleanup.json',
            '--version-date', current['data'].get('version-date') or '', '--force')
        save('policy_id_deleted', True)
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
            if S.get('policy_mode') == 'shared':
                fail('Policy compartilhada nao pode ser excluida pelo laboratorio.')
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
