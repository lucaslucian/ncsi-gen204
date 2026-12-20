# NCSI Server para Home Assistant

Responde às sondas HTTP de conectividade na rede local e publica o estado da internet no Home Assistant.

## Instalação

Você precisa de um Home Assistant com loja de aplicativos, porta **80/TCP** livre e acesso ao DNS da rede. Arquiteturas compatíveis: `amd64` e `aarch64`.

[![Adicionar repositório ao Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Flucaslucian%2Fncsi-gen204)

1. Clique no botão acima e confirme a adição do repositório.
2. Na loja de aplicativos, procure **NCSI Server** e clique em **Instalar**.
3. Em **Configuração**, selecione as sondas desejadas. Windows, Android e ChromeOS vêm ativos.
4. Clique em **Iniciar** e abra `http://IP_DO_HA/health`. Substitua `IP_DO_HA` pelo IP do Home Assistant.

<details>
<summary>Adicionar o repositório manualmente</summary>

Abra **Configurações → Aplicativos → Instalar aplicativo → ⋮ → Repositórios**.
Em versões anteriores, procure **Complementos**. Cole o endereço abaixo e clique em **Adicionar**.

```text
https://github.com/lucaslucian/ncsi-gen204
```

</details>

## DNS da rede

Crie registros locais apontando somente os domínios necessários para o IP do Home Assistant.

| Plataforma | Domínios |
|---|---|
| Windows | `www.msftconnecttest.com` |
| Android e ChromeOS | `connectivitycheck.gstatic.com`, `connectivitycheck.android.com` |

Para Windows, confira também a [sonda DNS](ncsi_server/DOCS.md#configurando-os-clientes). Para Apple, Linux e Firefox, consulte a [tabela de sondas](ncsi_server/DOCS.md#sondas-http) antes de alterar o DNS.

O servidor atende **HTTP na porta 80**. Validações HTTPS e DNS privado podem impedir a detecção local. Mantenha o serviço restrito à rede interna.

## Verificação

Com a internet disponível, abra `http://www.msftconnecttest.com/connecttest.txt` a partir de um cliente configurado. A resposta esperada é `Microsoft Connect Test`. Confira o contador `requests.connecttest` em `/health` para confirmar que a consulta chegou ao servidor local.

[Documentação](ncsi_server/DOCS.md) · [Histórico de versões](ncsi_server/CHANGELOG.md) · [Relatar problema](https://github.com/lucaslucian/ncsi-gen204/issues)

## Licença

Use, modifique e distribua livremente. Sem garantias. Teste antes de aplicar em produção.

*Este projeto foi desenvolvido com o auxílio de IA (Claude, da Anthropic).*
