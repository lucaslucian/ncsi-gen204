# NCSI Server

Servidor central de checagem de conectividade (NCSI do Windows,
`generate_204` do Android, e verificação real de internet via
Google/Cloudflare), rodando como add-on no Home Assistant OS.

Documentação completa (arquitetura, endpoints, configuração de
clientes, troubleshooting) na aba **Documentação** deste add-on.

## Índice

- [Arquitetura](#arquitetura)
- [Endpoints expostos](#endpoints-expostos)
- [Configuração do add-on](#configuração-do-add-on)
- [Comportamentos importantes](#comportamentos-importantes)
- [Configurando os clientes](#configurando-os-clientes)
- [Sensores publicados](#sensores-publicados)
- [Testando](#testando)
- [Troubleshooting](#troubleshooting)

## Arquitetura

O add-on escuta na **porta 80 do host** (`host_network: true` no
`config.yaml`), porque o NCSI do Windows sempre sonda a porta 80 —
não há como configurar outra porta no lado do cliente.

Fluxo de uma sonda do Windows:

1. Windows resolve `www.msftconnecttest.com` via DNS.
2. Seu servidor DNS interno (não faz parte deste add-on) responde com
   o IP da instância do Home Assistant.
3. Windows faz `GET http://<IP_do_HA>/connecttest.txt`.
4. O add-on responde `"Microsoft Connect Test"` (200) **se** a
   checagem real de internet (Google/Cloudflare) estiver OK, ou `503`
   caso contrário.
5. Windows também resolve `dns.msftncsi.com` e compara o IP retornado
   com um valor esperado — por isso o `.reg` também ajusta
   `ActiveDnsProbeContent` (veja [Configurando os clientes](#configurando-os-clientes)).

O mesmo vale para o Android via `connectivitycheck.gstatic.com` /
`connectivitycheck.android.com`, com endpoint `/generate_204`.

## Endpoints expostos

| Endpoint | Usado por | Resposta OK | Resposta sem internet |
|---|---|---|---|
| `GET /connecttest.txt` | Windows NCSI | `200` `"Microsoft Connect Test"` | `503` `"No Internet"` |
| `GET /ncsi.txt` | Windows NCSI (legado) | `200` `"Microsoft NCSI"` | `503` `"No Internet"` |
| `GET /redirect` | Windows (sonda de redirect) | `204` sempre | `204` sempre |
| `GET /generate_204`, `/gen_204` | Android | `204` sem corpo | `503` `"No Internet"` |
| `GET /health` | Monitoramento externo | `200` com status detalhado | `200` com status detalhado |

Exemplo de resposta do `/health` (`Content-Type: application/json`):
```json
{
  "status": "ok",
  "version": "1.2.2",
  "timestamp": "2026-08-14T22:39:08",
  "uptime_seconds": 86412,
  "uptime_human": "1 day, 0:00:12",
  "internet": {
    "enabled": true,
    "available": true,
    "ipv4": true,
    "ipv6": false,
    "last_check": "2026-08-14T22:39:08",
    "check_interval_seconds": 60,
    "require_all_targets": false,
    "targets": [
      { "name": "Google (v4)", "ip": "8.8.8.8", "family": "ipv4", "online": true },
      { "name": "Cloudflare (v4)", "ip": "1.1.1.1", "family": "ipv4", "online": true },
      { "name": "Google (v6)", "ip": "2001:4860:4860::8888", "family": "ipv6", "online": false }
    ]
  },
  "features": {
    "subnet_filter": false,
    "internet_check": true,
    "android_check": true,
    "ipv6": true
  },
  "requests": {
    "total": 4231,
    "connecttest": 3800,
    "ncsi": 120,
    "android": 300,
    "health": 8,
    "forbidden": 0,
    "not_found": 3,
    "method_not_allowed": 0
  }
}
```

`status: "ok"` reflete que o **servidor** está de pé — não confundir
com `internet.available`, que reflete o status real da conectividade.
Isso é proposital: o `HEALTHCHECK` nativo do `Dockerfile` (consultado
automaticamente pelo Supervisor) deve reiniciar o add-on se o
*servidor* travar, não simplesmente porque a internet caiu (que é um
estado legítimo a ser refletido aos clientes, não um bug do add-on).

Todos os endpoints aceitam `GET` e `HEAD`. Qualquer outro método
recebe `405`. Rotas não reconhecidas recebem `404`.

## Configuração do add-on

Todas as opções abaixo ficam disponíveis na aba **Configuração** do
add-on na interface do Home Assistant, com nome e descrição traduzidos
(inclusive em português).

| Opção | Padrão | Descrição |
|---|---|---|
| `allowed_subnet` | `10.0.0.0/24` | CIDR IPv4 permitido a receber respostas (só aplica se `subnet_filter=true`) |
| `allowed_subnet_v6` | `""` | CIDR IPv6 permitido (vazio = não filtra IPv6, mesmo com `subnet_filter=true`) |
| `features.subnet_filter` | `false` | Restringe respostas por subnet; clientes fora recebem `403` |
| `features.internet_check` | `true` | Checa internet real antes de responder OK nas sondas. Se `false`, sempre responde sucesso (comportamento "sempre conectado", como o script original) |
| `features.android_check` | `true` | Habilita `/generate_204` e `/gen_204` |
| `features.ipv6` | `true` | Inclui os alvos IPv6 (Google/Cloudflare) na checagem de internet |
| `internet_check.interval_seconds` | `60` | Intervalo entre checagens reais de internet (resultado fica em cache nesse período) |
| `internet_check.timeout_ms` | `1500` | Timeout por tentativa de conexão TCP a cada alvo |
| `internet_check.require_all_targets` | `false` | `true` = todos os alvos de uma família (v4/v6) precisam responder para considerar online; `false` = um já basta |
| `logging.max_size_mb` | `1` | Rotaciona para um novo arquivo de log ao passar desse tamanho |
| `logging.retention_days` | `3` | Apaga arquivos de log com mais de N dias |
| `logging.verbose_requests` | `true` | `true` = loga toda requisição (comportamento original). `false` = loga só o que já é tratado como aviso/erro (`403`, `404`, `405`, `503`, exceções) — respostas esperadas (`200`/`204` em rotas reconhecidas) deixam de gerar linha de log |
| `publish_sensors` | `true` | Publica sensores no Home Assistant (ver abaixo) |

Alvos usados na checagem real de internet (fixos no código, não
editáveis via UI): `8.8.8.8`, `8.8.4.4`, `1.1.1.1`, `1.0.0.1` (IPv4) e
`2001:4860:4860::8888`, `2606:4700:4700::1111` (IPv6), todos na porta
`443`.

## Comportamentos importantes

Alguns efeitos colaterais das opções não são óbvios só pela tabela
acima — vale ler antes de desligar alguma flag.

**`features.internet_check: false`**
Desliga completamente a checagem real de internet, não só "para de
atualizar":
- A thread de checagem **nunca inicia** — nenhuma conexão é feita
  contra Google/Cloudflare, nenhum uso de rede extra.
- `/connecttest.txt`, `/ncsi.txt` e `/generate_204` respondem
  **sempre sucesso**, mesmo que a internet real esteja fora do ar.
  É o comportamento "sempre conectado" (igual ao script original que
  inspirou este add-on).
- **Nenhum sensor de internet é publicado** (`sensor.ncsi_internet`,
  `_ipv4`, `_ipv6`) — a publicação inteira vive dentro do ciclo de
  checagem, que não roda. Se você já tinha esses sensores de uma
  execução anterior com `internet_check: true`, eles ficam com o
  último valor conhecido, parados, no Home Assistant (o add-on não os
  remove).
- No `/health`, o bloco `internet` aparece com `"enabled": false` e os
  campos `available`/`ipv4`/`ipv6` ficam presos nos valores padrão
  (`true`), e `targets` vem vazio — isso **não** significa que a
  internet foi testada e está OK, significa que não foi testada.

**`features.ipv6: false`**
Os 2 alvos IPv6 (Google e Cloudflare) são **excluídos da checagem**,
não apenas ignorados no resultado — economiza o tempo de timeout
deles a cada ciclo. Consequências:
- `internet.ipv6` no `/health` sempre aparece `false`, e `targets` só
  lista os 4 alvos IPv4.
- `sensor.ncsi_internet_ipv6` **não é publicado** no Home Assistant
  (em vez de publicar sempre "off", o que seria enganoso — pareceria
  que a internet IPv6 caiu, quando na verdade nunca foi testada).
- Isso é independente de você ter configurado `ActiveWebProbeHostV6`
  no `.reg` dos clientes Windows — a sonda IPv6 do Windows continua
  recebendo resposta normal (a menos que `internet_check` também
  esteja desligado ou a checagem IPv4 já tenha falhado).

**`features.android_check: false`**
`/generate_204` e `/gen_204` deixam de ser reconhecidos e passam a
cair no tratamento padrão de rota desconhecida: `404 Not Found`. Isso
faz o Android voltar a considerar a rede "sem internet" (ou "rede
sem acesso à internet"), então só desligue se você não usa a checagem
do Android nessa rede.

**`/health` não é desligável**
Diferente das outras funções, `/health` **não tem toggle** — ele é
sempre servido, independente da configuração. Isso é proposital: o
`HEALTHCHECK` nativo do `Dockerfile` depende desse endpoint, e o
Supervisor consulta o status de saúde do container automaticamente
para decidir se reinicia o add-on (não é preciso — e desde versões
recentes do Supervisor, nem é mais aceito — declarar um campo
`watchdog` no `config.yaml` para isso). Tornar `/health` opcional
permitiria configurar sem querer um loop de reinício (o Supervisor
ficaria reiniciando um add-on que na verdade está funcionando
normalmente, só porque `/health` sumiu). Se você só quer reduzir
ruído no log desse endpoint, ele não é contabilizado nos contadores
de erro (`not_found`, etc.) e pode ser filtrado depois via
`logging.retention_days` menor.

**`features.subnet_filter: true` com `allowed_subnet_v6` vazio**
`subnet_filter` liga o filtro, mas cada família de IP (v4/v6) só é
filtrada se o CIDR correspondente estiver preenchido. Deixar
`allowed_subnet_v6` vazio com `subnet_filter: true` significa
"filtra IPv4 pelo `allowed_subnet`, mas aceita qualquer cliente
IPv6" — não é um bug, é o comportamento esperado para redes que só
têm CIDR IPv4 definido, mas pode surpreender quem espera que o filtro
cubra as duas famílias igualmente.

**`internet_check.require_all_targets: true` com `features.ipv6: false`**
Como não sobra nenhum alvo IPv6 pra testar, `internet.ipv6` no
`/health` sempre será `false` (nunca `true`) — o cálculo trata "sem
alvos para testar" como "não confirmado", nunca como "aprovado por
omissão".

**`logging.verbose_requests: false`**
Reduz bastante o volume de log em redes com muitos clientes ou
sondas frequentes — só continuam sendo gravadas as linhas que já
eram marcadas como aviso/erro no código: filtro de subnet (`403`),
método não permitido (`405`), rota desconhecida (`404`), sondas
respondendo `503` por falta de internet real, e qualquer exceção
inesperada durante o processamento. Requisições legítimas e
esperadas (`200`/`204` em `/connecttest.txt`, `/ncsi.txt`,
`/generate_204`, `/health`, `/redirect`) deixam de gerar linha de
log. Mensagens de sistema (inicialização, resumo da checagem
periódica de internet, limpeza de logs antigos) **não são afetadas**
por essa opção — continuam sendo gravadas de qualquer forma, já que
não são ruído por-requisição. Combine com `logging.retention_days`
baixo se quiser manter os arquivos ainda mais enxutos.

**Recarga de configuração é automática, mas não instantânea**
O add-on observa o timestamp de modificação de `/data/options.json` e
recarrega a config assim que ele muda (checagem leve a cada ~3s, sem
reparsear o JSON à toa quando nada mudou) — você vai ver uma linha
`Configuração recarregada` no log quando isso acontecer, tipicamente
poucos segundos depois de salvar na aba Configuração. Uma ressalva:
- **Exceção**: ligar `features.internet_check` de `false` para
  `true` em tempo real *não* inicia a checagem de internet. A thread
  de checagem só é criada uma vez, na inicialização, se a opção já
  estava `true` naquele momento. Se você mudou de `false` para
  `true`, reinicie o add-on manualmente (aba Info → Reiniciar) para
  que a checagem realmente comece a rodar.

## Configurando os clientes

### 1. DNS interno

No seu servidor DNS, aponte os seguintes domínios para o IP da
instância do Home Assistant:

```
www.msftconnecttest.com        -> IP_do_HA
ipv6.msftconnecttest.com       -> IPv6_do_HA (se aplicável)
connectivitycheck.gstatic.com  -> IP_do_HA
connectivitycheck.android.com  -> IP_do_HA
```

Para `dns.msftncsi.com`, você tem duas opções:
- **Opção simples**: aponte para o IP literal `131.107.255.255` (não
  precisa responder nada, é só o valor que o Windows compara) e não
  mexa em nada nos clientes.
- **Opção via registro**: aponte para o IP do HA normalmente, e use o
  `.reg` abaixo para ajustar o valor esperado no Windows.

### 2. Registro do Windows (`.reg`)

Nos clientes Windows, importe um `.reg` ajustando as chaves em
`HKLM\SYSTEM\CurrentControlSet\Services\NlaSvc\Parameters\Internet`:

```reg
Windows Registry Editor Version 5.00

[HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\NlaSvc\Parameters\Internet]
"EnableActiveProbing"=dword:00000001
"ActiveWebProbeHost"="IP_DO_HA"
"ActiveWebProbePath"="connecttest.txt"
"ActiveWebProbeContent"="Microsoft Connect Test"
"ActiveDnsProbeHost"="IP_DO_HA"
"ActiveDnsProbeContent"="IP_DO_HA"
```

Para IPv6, adicione também `ActiveWebProbeHostV6`,
`ActiveWebProbePathV6`, `ActiveWebProbeContentV6`,
`ActiveDnsProbeHostV6`, `ActiveDnsProbeContentV6` com o IPv6 do HA.

Reinicie o serviço `NlaSvc` (ou a máquina) depois de importar.

Distribua em massa via GPO (Computer Configuration → Preferences →
Windows Settings → Registry) ou script de logon.

### 3. Android

Se o DNS interno já resolve `connectivitycheck.gstatic.com` e
`connectivitycheck.android.com` para o IP do HA, nenhuma configuração
adicional é necessária no aparelho — o Android usa esses domínios
diretamente, sem chave de registro equivalente ao Windows.

## Sensores publicados

Com `publish_sensors: true` e `features.internet_check: true`, o
add-on cria/atualiza automaticamente:

- `sensor.ncsi_internet` — `on`/`off`, status geral (IPv4 OR IPv6, ou
  AND se `require_all_targets=true`)
- `sensor.ncsi_internet_ipv4` — `on`/`off`
- `sensor.ncsi_internet_ipv6` — `on`/`off`, **só é criado se
  `features.ipv6: true`**; com IPv6 desligado, esse sensor
  simplesmente não existe (ver [Comportamentos importantes](#comportamentos-importantes))

Se `internet_check: false`, nenhum desses três sensores é publicado.

Exemplo de automação para notificar queda de internet:

```yaml
automation:
  - alias: "Avisar queda de internet"
    trigger:
      - platform: state
        entity_id: sensor.ncsi_internet
        to: "off"
        for: "00:02:00"
    action:
      - service: notify.mobile_app_seu_celular
        data:
          message: "Internet caiu (checado via NCSI Server)"
```

## Testando

Da própria instância do Home Assistant ou de qualquer máquina na rede:

```bash
curl -i http://IP_DO_HA/connecttest.txt
curl -i http://IP_DO_HA/ncsi.txt
curl -i http://IP_DO_HA/generate_204
curl -i http://IP_DO_HA/health
```

Um `curl` retornando `200`/`204` confirma que o add-on está
respondendo. Se vier `503`, o add-on está de pé mas concluiu que não
há internet real — confira `internet_check` nos logs.

## Troubleshooting

**Add-on não inicia / erro de porta em uso**
A porta 80 do host precisa estar livre — o add-on **detecta isso antes
de subir** e encerra com uma mensagem clara no log
(`ERRO CRITICO: a porta 80 ja esta em uso...`), em vez de crashar sem
explicação. Isso raramente é um problema no HAOS, mas se outro add-on
(ex: NGINX Proxy Manager, outro servidor web) já usa a 80, pare-o ou
mude a porta dele e reinicie o NCSI Server.

**Cliente Windows continua mostrando "Sem Internet, protegida"**
- Confirme que o DNS interno resolve os domínios corretamente
  (`nslookup www.msftconnecttest.com` na máquina cliente).
- Confirme que `ActiveDnsProbeContent` bate com o que
  `dns.msftncsi.com` de fato resolve (veja seção DNS acima).
- Reinicie o `NlaSvc` ou a máquina depois de importar o `.reg`.
- Cheque `curl http://IP_DO_HA/connecttest.txt` diretamente da máquina
  cliente para descartar problema de rede/firewall entre cliente e HA.

**`sensor.ncsi_internet` não aparece no Home Assistant**
Confirme `publish_sensors: true` nas opções e veja os logs do add-on
por mensagens de "Falha ao publicar sensor" (geralmente indica
problema de permissão — confira se `hassio_api`/`homeassistant_api`
estão `true` no `config.yaml`, já vem assim por padrão neste add-on).

**Internet caiu mas os clientes continuam achando que está tudo bem**
Isso só deveria acontecer se `features.internet_check: false`. Com
`true` (padrão), o add-on reflete o status real — dê um tempo até o
próximo ciclo de `internet_check.interval_seconds` para o cache
atualizar.
