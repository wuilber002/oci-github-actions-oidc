# Verificações locais do catálogo

[Leia este arquivo em inglês](README.en.md)

Execute na raiz do catálogo em Linux/WSL, sem credenciais OCI/GitHub. Os testes usam serviços simulados e repositórios Git temporários locais. Não criam, alteram ou removem recursos nos serviços.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r tests/requirements.txt
python3 -m unittest discover -s tests -v
```

Cobertura: regressão do RPST/Object Storage, perfil temporário do AIDP, cópia em repositório existente, implantação/retomada/limpeza dos labs, envio do JWT GitHub, tipos de token, chave pública correspondente ao signer UPST, chamada Users com Bearer, mascaramento, bloqueio de branch e rejeições esperadas. O retorno inesperado de sucesso em um teste negativo faz o teste falhar.

Os testes não comprovam a autorização real nem a disponibilidade das funções em um Identity Domain. Essa validação exige executar os workflows conforme o README de cada lab. Os testes negativos devem ser precedidos de uma execução positiva no mesmo ambiente.
