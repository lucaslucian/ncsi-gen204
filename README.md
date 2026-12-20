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

## Redirecionamentos DNS

Ative as sondas desejadas em **Configuração**. No DNS da rede, crie registros **A** para o IPv4 do Home Assistant e, se o IPv6 estiver operacional, **AAAA** para o IPv6 dele. Use apenas os nomes exatos da tabela, sem curingas.

| Plataforma | Domínio | Destino |
|---|---|---|
| Windows | `www.msftconnecttest.com` | IPv4 do HA |
| Windows IPv6 | `ipv6.msftconnecttest.com` | IPv6 do HA |
| Windows legado | `www.msftncsi.com` | IPv4 do HA |
| Android e ChromeOS | `connectivitycheck.gstatic.com` | IP do HA |
| Android | `connectivitycheck.android.com` | IP do HA |
| Apple | `captive.apple.com` | IP do HA |
| Ubuntu | `connectivity-check.ubuntu.com` | IP do HA |
| Debian | `network-test.debian.org` | IP do HA |
| Arch Linux | `ping.archlinux.org` | IP do HA |
| Firefox | `firefox-portal-detection.com` | IP do HA |
| Firefox legado | `detectportal.firefox.com` | IP do HA |

**Windows — sonda DNS.** Se `dns.msftncsi.com` já resolve corretamente, mantenha a resposta original. Se precisar criar registros locais, o Windows com configuração padrão espera `131.107.255.255` (A) e `fd3e:4f5a:5b81::1` (AAAA). Só aponte esse nome para o HA se também ajustar o valor esperado nos clientes.

**Linux — configuração direta.** No NetworkManager, configure a URI no cliente e substitua `IP_DO_HA` pelo endereço do servidor. Evite redirecionar `fedoraproject.org` inteiro, pois isso afeta o site da distribuição.

| Sonda | URI | Resposta esperada |
|---|---|---|
| NetworkManager | `http://IP_DO_HA/networkmanager` | `NetworkManager is online` |
| Fedora | `http://IP_DO_HA/static/hotspot.txt` | `OK` |

O servidor atende **HTTP na porta 80**. O DNS também afeta conexões HTTPS, que podem falhar por certificado. Teste primeiro em um cliente e mantenha o serviço restrito à rede interna.

## Verificação

Com a internet disponível, abra `http://www.msftconnecttest.com/connecttest.txt` a partir de um cliente configurado. A resposta esperada é `Microsoft Connect Test`. Confira o contador `requests.connecttest` em `/health` para confirmar que a consulta chegou ao servidor local.

[Documentação](ncsi_server/DOCS.md) · [Histórico de versões](ncsi_server/CHANGELOG.md) · [Relatar problema](https://github.com/lucaslucian/ncsi-gen204/issues)

## Licença

Use, modifique e distribua livremente. Sem garantias. Teste antes de aplicar em produção.

*Este projeto foi desenvolvido com o auxílio de IA (Claude, da Anthropic).*
