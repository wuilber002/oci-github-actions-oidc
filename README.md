# Laboratórios GitHub Actions e OCI com OIDC

[Leia este arquivo em inglês](README.en.md)

Cinco cenários de laboratório para comparar a troca do token OIDC do GitHub por credenciais temporárias OCI. Todos executam em runners hospedados no GitHub e usam os CLIs OCI e GitHub na configuração local.

| Lab | Token recebido | Identidade representada | Validação |
| --- | --- | --- | --- |
| [RPST / Object Storage](labs/rpst/object_storage/README.md) | Resource Principal Session Token | Workload federado | Listar até 10 objetos de um bucket |
| [RPST / AIDP](labs/rpst/aidp/README.md) | Resource Principal Session Token | Workload federado | Enviar e confirmar notebook pela CLI AIDP |
| [OAuth Access Token](labs/oauth/README.md) | OAuth Access Token | Service user por impersonação | Consultar o usuário de teste na API do Identity Domain |
| [UPST / Object Storage](labs/upst/README.md) | User Principal Security Token | Service user por impersonação | Listar até 10 objetos de um bucket |
| [UPST / AIDP](labs/upst/aidp/README.md) | User Principal Security Token | Service user por impersonação | Enviar notebook a um workspace |

**Os fluxos deste repositório autenticam a troca com Client ID e Client Secret.** O Client Secret é persistente e fica em GitHub Actions Secrets. Os JWTs e os tokens recebidos são temporários; RPST e UPST também usam uma chave RSA temporária por execução. Isso não demonstra autenticação sem segredo persistente.

Valide cada integração executando o workflow e conferindo o resultado esperado no guia do laboratório. Testes locais simulados não substituem a verificação da troca de token e da autorização no ambiente OCI de destino.

## Começar

Os exemplos usam `sa-saopaulo-1` (São Paulo). Use a região correspondente aos recursos do ambiente. A home region do IAM é um parâmetro separado e deve corresponder à tenancy, mesmo quando for diferente de São Paulo.

```bash
git clone https://github.com/wuilber002/oci-github-actions-oidc.git
cd oci-github-actions-oidc

# Escolha uma pasta da tabela acima e copie somente este lab.
LAB_PATH=labs/rpst/aidp
LAB_DIR=oci-rpst-aidp-lab
mkdir "../$LAB_DIR"
cp -a "$LAB_PATH/." "../$LAB_DIR/"
cd "../$LAB_DIR"
```

Siga o README da pasta copiada. Ele cobre repositório novo ou existente, autenticação local, implantação, execução manual do workflow, resultados esperados e remoção. Cada lab é autossuficiente; não depende de arquivos das outras pastas. Os sublabs RPST compartilham o mecanismo de autenticação, mas validam serviços-alvo diferentes.

Use repositórios de teste dedicados e configurações locais separadas. Os roteiros interrompem se já houver outra trust do emissor GitHub no mesmo Identity Domain: **execute um lab por vez, limpe-o antes de testar o próximo, ou use domínios separados**. Não removem nem alteram automaticamente trusts existentes.

O catálogo deste repositório publica os workflows dentro de cada lab. Eles só passam a executar no seu repositório de teste depois que a pasta `.github/workflows/` for copiada para a raiz dele. Não é necessário configurar secrets no repositório público do catálogo.

## Fluxos de autenticação

### RPST: identidade do workload

```mermaid
flowchart LR
    G[OIDC do GitHub] --> E[Troca autenticada com Client ID e Secret]
    E --> R[RPST ligado a chave RSA temporaria]
    R --> O[Chamada OCI assinada e autorizada por policy com claims]
```

### OAuth: impersonação para APIs do Identity Domain

```mermaid
flowchart LR
    G[OIDC do GitHub] --> E[Troca autenticada com Client ID e Secret]
    E --> A[OAuth Access Token do service user]
    A --> U[API Users com Bearer e permissoes do dominio]
```

### UPST: impersonação para serviços OCI

```mermaid
flowchart LR
    G[OIDC do GitHub] --> E[Troca autenticada com Client ID e Secret]
    E --> U[UPST do service user ligado a chave RSA temporaria]
    U --> O[Object Storage ou AIDP com assinatura e policy do grupo]
    O --> A[No AIDP, permissao adicional no workspace]
```

O JWT GitHub identifica a origem da execução. O aplicativo OAuth autentica quem solicita a troca. A trust valida o emissor e as condições do JWT e define a identidade de destino. O token recebido autentica a chamada seguinte; as permissões continuam sendo avaliadas pela API de destino. A sessão administrativa local não é enviada aos workflows.

## Limpeza e atualização

Cada lab tem `scripts/cleanup.sh plan` e `scripts/cleanup.sh apply`, com estado local para retomar falhas. A limpeza remove os recursos criados pela integração e suas variáveis/secrets no GitHub, e desabilita o workflow. A exclusão opcional do repositório de teste e dos recursos OCI preexistentes está separada no respectivo guia.

Antes de atualizar uma implantação, preserve `.state/`, `.generated/` e `config/lab.env`. Execute a limpeza na mesma cópia usada para implantar a integração. Não substitua arquivos de estado ou parâmetros locais pelos exemplos distribuídos no catálogo.

## Documentação oficial

- [JWT para RPST](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_workload_id-federation.htm)
- [JWT para OAuth Access Token](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/token_exchange_grant_type_oauth.htm)
- [JWT para UPST](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/json_web_token_exchange.htm)
- [Uso de OAuth nas APIs do Identity Domain](https://docs.oracle.com/en-us/iaas/Content/Identity/api-getstarted/OATOAuthClientWebApp.htm)

## Verificação local do catálogo

Veja [tests/README.md](tests/README.md) para executar a regressão e os testes simulados sem acessar OCI ou GitHub.
