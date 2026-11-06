# Versão completa da Carteira na nuvem

O app atual da Carteira permanece em `app_portfolio.py`. A nova versão integrada usa
`cloud_app.py` como ponto de entrada e mantém os módulos locais do PC separados.

## Criar a segunda implantação

No Streamlit Community Cloud, crie um novo app apontando para o repositório privado
`mis4tuned/carteira-cripto-private`, branch `main`, com o arquivo principal
`cloud_app.py`. Não altere a implantação existente da Carteira.

## Configurar Secrets

Crie um fine-grained personal access token do GitHub limitado a este repositório,
com permissão **Contents: Read and write**. Não cole o token no código nem no chat.
Adicione-o aos Secrets do novo app:

```toml
[github]
token = "TOKEN_GITHUB_COM_ACESSO_LIMITADO"

[binance]
key = "CHAVE_API_BINANCE"
secret = "SEGREDO_API_BINANCE"
base_url = "https://api.binance.com"

[okx]
key = "CHAVE_API_OKX"
secret = "SEGREDO_API_OKX"
passphrase = "SENHA_API_OKX"
```

Configure as chaves de API diretamente nos Secrets da nuvem. Arquivos locais
`binance_config.json` e `okx_config.json` não devem ser enviados ao repositório.
As chaves da Binance/OKX devem ter somente as permissões necessárias; não habilite
saques.

## Dados compartilhados e conflitos

`transactions.csv` e `stakings.csv` são os dados compartilhados. Cada alteração na
nuvem cria um commit no histórico privado do GitHub; o sincronizador do PC precisa
estar ativo para trazer essas alterações de volta ao computador. Se PC e nuvem
alterarem o mesmo CSV ao mesmo tempo, a sincronização deve parar e sinalizar o
conflito em vez de sobrescrever uma das versões.
