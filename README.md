# NCSI Server Add-ons

[![Lint](https://github.com/lucaslucian/ncsi-gen204/actions/workflows/lint.yaml/badge.svg)](https://github.com/lucaslucian/ncsi-gen204/actions/workflows/lint.yaml)
[![Build de teste](https://github.com/lucaslucian/ncsi-gen204/actions/workflows/build.yaml/badge.svg)](https://github.com/lucaslucian/ncsi-gen204/actions/workflows/build.yaml)

Repositório de add-ons do Home Assistant com o **NCSI Server**: um
servidor central que resolve o problema de "Sem Internet, protegida"
no Windows (e o equivalente no Android) em redes locais isoladas,
corporativas, ou com proxy/firewall bloqueando os domínios reais da
Microsoft/Google/Cloudflare.

## O problema que isso resolve

O Windows decide se "tem internet" fazendo sondas automáticas contra
domínios da Microsoft (`www.msftconnecttest.com`, `dns.msftncsi.com`).
O Android faz o mesmo contra `connectivitycheck.gstatic.com`. Se sua
rede não alcança esses domínios — VLAN isolada, proxy corporativo,
firewall restritivo, ambiente sem saída internet real — o sistema
mostra "Sem Internet, protegida" (ou o ícone de rede limitada no
Android), mesmo que a rede local esteja funcionando perfeitamente.

Este add-on sobe um servidor HTTP que **responde essas sondas
localmente**, evitando o falso negativo. Ele vai além de simplesmente
fingir "sempre conectado": faz uma checagem real de conectividade
contra IPs do Google e Cloudflare antes de confirmar a resposta, então
se a internet de verdade cair, os clientes continuam refletindo o
status correto.

## Como funciona (visão geral)

```
Cliente Windows/Android  --(DNS interno)-->  aponta os domínios de sonda
                                              para o IP do Home Assistant
                          --(HTTP :80)-->     add-on responde as sondas,
                                              já validando internet real
```

Requisitos:
- Um servidor DNS na sua rede (não incluído neste add-on) resolvendo
  os domínios de sonda para o IP da sua instância do Home Assistant.
- Ajuste no registro do Windows (via `.reg`, incluído — ver instruções
  no [`ncsi_server/README.md`](./ncsi_server/README.md)) para que a
  sonda de DNS bata com o servidor central.

## Instalação

1. No Home Assistant: **Configurações → Add-ons → Loja de add-ons**.
2. Menu (⋮) → **Repositórios**.
3. Cole a URL deste repositório:
   `https://github.com/lucaslucian/ncsi-gen204`
4. Feche, atualize a loja (pode levar alguns segundos), e o add-on
   **NCSI Server** vai aparecer na lista.
5. Instale, configure na aba **Configuração**, e inicie.
6. Confira os logs na aba **Log** para confirmar que subiu sem erro.

Documentação completa de configuração, endpoints, DNS e troubleshooting
em [`ncsi_server/README.md`](./ncsi_server/README.md).

## Licença

Use, modifique e distribua livremente. Sem garantias — teste antes de
aplicar em produção.

## Suporte / problemas

Abra uma *issue* neste repositório descrevendo o comportamento
esperado vs. observado, incluindo trecho relevante do log do add-on
(aba **Log**, com `logging.retention_days` mantendo histórico em
`/data/ncsi_*.log` dentro do add-on).

Este é um projeto mantido no tempo livre, então correções e respostas
podem demorar um pouco — mas toda issue é lida e agradecida de
verdade. 🙂

---

*Este projeto foi desenvolvido com o auxílio de IA (Claude, da Anthropic).*

