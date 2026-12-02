"""Discover non-secret lab parameters with OCI/GitHub CLI; never creates cloud resources."""
import argparse
import configparser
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
ENV = ROOT / 'config/lab.env'
RECORD = ROOT / '.state/env-preparation.json'
STATE = ROOT / '.state/resources.json'


def read_json(path):
    return json.loads(path.read_text()) if path.exists() else {}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def cli(program, args, parse=True):
    response = subprocess.run([program, *args], cwd=ROOT, text=True, capture_output=True)
    if response.returncode:
        if program == 'git':
            raise RuntimeError('Nao foi possivel descobrir o repositorio GitHub pelo Git local. Se esta pasta foi extraida de um ZIP ou nao tem origin, informe --repository dono/repositorio. Exemplo: bash scripts/prepare-env.sh plan --repository seu-usuario/oci-oauth-lab. O repositorio informado precisa existir no GitHub. Nenhuma consulta OCI foi executada nesta etapa.')
        operation = ' '.join(args[:3]) if program != 'oci' else 'consulta OCI'
        raise RuntimeError(f'{program}: falha em {operation}. Confira login, profile e permissoes. Saida bruta omitida para proteger credenciais.')
    return json.loads(response.stdout) if parse else response.stdout.strip()


def cleanup(dry_run=False):
    record = read_json(RECORD)
    if not record:
        print('Nenhum lab.env gerado automaticamente registrado; arquivo local preservado.')
        return
    if dry_run:
        print('Apos remover a integracao, config/lab.env sera removido se ainda corresponder ao arquivo gerado.')
        return
    state = read_json(STATE)
    if state and state.get('cleanup_complete') is not True:
        raise RuntimeError('Conclua a remocao da integracao antes de remover config/lab.env. Execute bash scripts/cleanup.sh apply.')
    if ENV.exists():
        if hashlib.sha256(ENV.read_bytes()).hexdigest() != record['sha256']:
            print('config/lab.env foi alterado depois da geracao e foi preservado. Revise e remova manualmente se nao for mais necessario.')
            return
        ENV.unlink()
        print('config/lab.env gerado automaticamente foi removido.')
    record['removed'] = True
    write_json(RECORD, record)


def prepare(args):
    programs = ('oci', 'gh') if args.repository else ('oci', 'gh', 'git')
    for program in programs:
        if not shutil.which(program):
            raise RuntimeError(f'Instale {program} no Linux/WSL antes de continuar.')
    local_branch = None
    if args.repository:
        repository = args.repository
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository) or repository.endswith('.git'):
            raise RuntimeError('--repository precisa ter o formato dono/repositorio, sem URL nem .git.')
    else:
        git_root = Path(cli('git', ['rev-parse', '--show-toplevel'], parse=False)).resolve()
        if git_root != ROOT:
            raise RuntimeError('Esta pasta nao e a raiz do repositorio de teste. Informe --repository dono/repositorio para preparar o ambiente sem depender do Git local.')
        remote = cli('git', ['remote', 'get-url', 'origin'], parse=False)
        match = re.fullmatch(r'(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?', remote)
        if not match:
            raise RuntimeError('origin precisa apontar para github.com por HTTPS ou SSH. Alternativamente, informe --repository dono/repositorio.')
        repository = match.group(1)
        local_branch = cli('git', ['branch', '--show-current'], parse=False)
    repo = cli('gh', ['api', 'repos/' + repository])
    if repo.get('permissions', {}).get('admin') is not True:
        raise RuntimeError('A conta gh precisa administrar o repositorio de teste. Confira gh auth status.')
    branch = repo.get('default_branch', '')
    if not branch:
        raise RuntimeError('O repositorio GitHub precisa ter uma branch padrao definida. Conclua a preparacao do repositorio antes de continuar.')
    if local_branch is not None and local_branch != branch:
        raise RuntimeError('Selecione localmente a branch padrao do repositorio ou informe --repository dono/repositorio para preparar os parametros sem usar o checkout local.')
    # Credentials remain under the OCI CLI's own resolution rules. The file is
    # optional here and is read only to discover non-secret tenancy/region data.
    config_path = Path(args.config_file or os.environ.get('OCI_CLI_CONFIG_FILE', '~/.oci/config')).expanduser()
    config = configparser.ConfigParser(interpolation=None)
    if not ((args.tenancy_id or os.environ.get('OCI_CLI_TENANCY')) and (args.region or os.environ.get('OCI_CLI_REGION'))):
        try:
            config.read(config_path)
        except configparser.Error:
            raise RuntimeError('Arquivo de configuracao OCI invalido. Corrija o arquivo ou forneca OCI_CLI_TENANCY e OCI_CLI_REGION. Conteudo omitido para proteger credenciais.') from None
    profile_name = args.profile or os.environ.get('OCI_CLI_PROFILE', 'DEFAULT')
    profile = config[profile_name] if profile_name == 'DEFAULT' or config.has_section(profile_name) else {}
    tenancy = args.tenancy_id or os.environ.get('OCI_CLI_TENANCY') or profile.get('tenancy', '')
    region = args.region or os.environ.get('OCI_CLI_REGION') or profile.get('region', '')
    if not tenancy.startswith('ocid1.tenancy.'):
        raise RuntimeError('Tenancy nao identificada. Exporte OCI_CLI_TENANCY ou informe --tenancy-id; alternativamente use um profile com tenancy configurada. Nao envie credenciais.')
    if not region:
        raise RuntimeError('Regiao nao identificada. Exporte OCI_CLI_REGION ou informe --region sa-saopaulo-1; alternativamente use a regiao do profile.')
    global_args = ['--output', 'json']
    if args.config_file:
        global_args += ['--config-file', str(config_path)]
    if args.profile:
        global_args += ['--profile', args.profile]
    if args.auth:
        global_args += ['--auth', args.auth]
    def oci(*command):
        return cli('oci', global_args + list(command))['data']
    regions = oci('iam', 'region-subscription', 'list', '--region', region, '--tenancy-id', tenancy, '--all')
    homes = [r['region-name'] for r in regions if r.get('is-home-region')]
    if len(homes) != 1:
        raise RuntimeError('Nao foi possivel descobrir a home region da tenancy. Confira o profile e suas permissoes IAM.')
    home = homes[0]
    if args.domain_id:
        domain = oci('iam', 'domain', 'get', '--region', home, '--domain-id', args.domain_id)
    else:
        domains = oci('iam', 'domain', 'list', '--region', home, '--compartment-id', tenancy, '--all')
        domains = [d for d in domains if d.get('lifecycle-state') == 'ACTIVE']
        if len(domains) != 1:
            options = '\n'.join(d.get('display-name', 'domain') + ': ' + d['id'] for d in domains)
            raise RuntimeError('Informe --domain-id para selecionar um Identity Domain existente. Dominios ativos na tenancy:\n'
                + (options or 'Nenhum na raiz. Consulte o administrador para o OCID do dominio em outro compartment.'))
        domain = domains[0]
    url = domain['url'].rstrip('/')
    if not re.fullmatch(r'https://[A-Za-z0-9-]+\.identity\.oraclecloud\.com(?::443)?', url):
        raise RuntimeError('O dominio selecionado nao fornece a URL de um Identity Domain OCI comercial.')
    name = args.name or 'github-oauth-' + str(repo['id'])
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,65}', name):
        raise RuntimeError('--name aceita ate 65 letras, numeros, pontos, hifens ou sublinhados.')
    values = dict(GITHUB_REPOSITORY=repo['full_name'], GITHUB_BRANCH=branch, OCI_DOMAIN_URL=url,
        OCI_ADMIN_PROFILE=args.profile or 'inherit', OCI_ADMIN_AUTH=args.auth or 'inherit', OCI_REGION=region,
        OCI_APP_NAME=name + '-app', OCI_TRUST_NAME=name + '-trust', OCI_SERVICE_USER=name + '-service',
        OIDC_AUDIENCE=name, OCI_SCOPE='urn:opc:idm:__myscopes__')
    # Only explicit non-secret overrides are saved. Existing CLI environment
    # variables, including credential locations, are inherited without copying.
    if args.config_file:
        values['OCI_CLI_CONFIG_FILE'] = str(config_path)
    content = '# Gerado por scripts/prepare-env.sh. Dados locais; nao publicar.\n'
    content += '# Este arquivo nao contem Client Secret, tokens ou chaves.\n'
    content += ''.join(key + '=' + shlex.quote(value) + '\n' for key, value in values.items())
    plan = ROOT / '.generated/environment-plan.json'
    write_json(plan, {'parameters': values, 'domain_ocid': domain['id'],
        'oci_resources_to_create_here': [], 'next_step': 'scripts/configure.sh plan'})
    print('Repositorio: ' + values['GITHUB_REPOSITORY'] + '; branch: ' + branch)
    print('Dominio selecionado: ' + domain['id'])
    if args.mode == 'plan':
        print('Plan concluido. Revise .generated/environment-plan.json. Nenhum arquivo lab.env ou recurso OCI criado.')
        return
    new_hash = hashlib.sha256(content.encode()).hexdigest()
    if ENV.exists() and ENV.read_bytes() == content.encode():
        record = read_json(RECORD)
        if record.get('sha256') != new_hash:
            write_json(RECORD, {'sha256': new_hash, 'removed': False})
        print('config/lab.env ja corresponde aos valores consultados; nenhuma alteracao.')
        return
    state = read_json(STATE)
    if state:
        raise RuntimeError('Ja existe estado de integracao nesta copia. Preserve config/lab.env; conclua a limpeza e use uma copia limpa para outro ambiente.')
    if ENV.exists() and not args.refresh:
        raise RuntimeError('config/lab.env ja existe. Revise-o ou use --refresh para substitui-lo pelos valores consultados, antes de implantar a integracao.')
    temporary = ENV.with_suffix('.tmp')
    temporary.write_text(content)
    temporary.replace(ENV)
    write_json(RECORD, {'sha256': new_hash, 'removed': False})
    print('config/lab.env gerado. Execute bash scripts/configure.sh check e bash scripts/configure.sh plan.')
    print('Esta etapa nao cria recursos OCI. A implantacao ocorre em scripts/configure.sh apply.')


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description='Consultar OCI e GitHub para gerar config/lab.env do lab OAuth.')
    parser.add_argument('mode', choices=['plan', 'apply', 'cleanup'], nargs='?', default='plan')
    parser.add_argument('--profile', help='Sobrescrever o profile do CLI; omitido, herda OCI_CLI_PROFILE e os padroes do CLI.')
    parser.add_argument('--auth', help='Sobrescrever o metodo de autenticacao OCI CLI; omitido, preserva OCI_CLI_AUTH e o padrao do CLI.')
    parser.add_argument('--repository', help='Repositorio GitHub dono/nome; dispensa .git e origin na pasta local.')
    parser.add_argument('--region')
    parser.add_argument('--tenancy-id', help='OCID nao secreto da tenancy se indisponivel no ambiente/profile.')
    parser.add_argument('--config-file')
    parser.add_argument('--domain-id', help='OCID do Identity Domain existente, inclusive em outro compartment.')
    parser.add_argument('--name', help='Prefixo exclusivo para nomes dos recursos a criar na implantacao.')
    parser.add_argument('--refresh', action='store_true', help='Substituir lab.env existente se ainda nao ha implantacao.')
    parser.add_argument('--dry-run', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        cleanup(args.dry_run) if args.mode == 'cleanup' else prepare(args)
    except (RuntimeError, ValueError, KeyError, OSError) as error:
        message = str(error) if isinstance(error, RuntimeError) else 'Resposta ou configuracao local inesperada. Confira o profile OCI e o guia do lab.'
        sys.exit('ERRO: ' + message)


if __name__ == '__main__':
    main()
