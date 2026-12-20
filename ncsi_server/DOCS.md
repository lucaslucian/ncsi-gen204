# NCSI Server

O add-on responde às sondas HTTP do Windows e do Android na porta 80 do
Home Assistant. O teste de conectividade mede o acesso TCP do servidor
aos destinos abaixo. Cada cliente pode ter rotas ou restrições diferentes.

## Endpoints expostos

| Endpoint | Usado por | Resposta OK | Resposta sem internet |
|---|---|---|---|
| `GET /connecttest.txt` | Windows NCSI | `200` `"Microsoft Connect Test"` | `503` `"No Internet"` |
| `GET /ncsi.txt` | Windows NCSI (legado) | `200` `"Microsoft NCSI"` | `503` `"No Internet"` |
| `GET /redirect` | Windows (sonda de redirect) | `204` sempre | `204` sempre |
| `GET /generate_204`, `/gen_204` | Android | `204` sem corpo | `503` `"No Internet"` |
| `GET /health` | Monitoramento externo | `200` com status detalhado | `200` com status detalhado |

Use GET ou HEAD. Outros métodos recebem 405. Rotas desconhecidas ou
desativadas recebem 404. As rotas /ncsi/connecttest.txt e /ncsi/ncsi.txt
também funcionam. O /health local continua acessível para o Docker mesmo
com o filtro ativo. Consulte internet.available no JSON para o estado da rede.

## Configuração do add-on

Todas as opções abaixo ficam disponíveis na aba **Configuração** do
add-on na interface do Home Assistant, com nome e descrição traduzidos
(inclusive em português).

| Opção | Padrão | Descrição |
|---|---|---|
| `allowed_subnet` | `10.0.0.0/24` | CIDR IPv4 permitido a receber respostas (só aplica se `subnet_filter=true`) |
| `allowed_subnet_v6` | `""` | CIDR IPv6 permitido (vazio bloqueia IPv6 com o filtro ativo) |
| `features.subnet_filter` | `false` | Restringe respostas por subnet; clientes fora recebem `403` |
| `features.internet_check` | `true` | Checa internet real antes de responder OK nas sondas. Se `false`, sempre responde sucesso (comportamento "sempre conectado", como o script original) |
| `features.android_check` | `true` | Habilita `/generate_204` e `/gen_204` |
| `features.ipv6` | `true` | Inclui os alvos IPv6 (Google/Cloudflare) na checagem de internet |
| `internet_check.interval_seconds` | `60` | Intervalo entre checagens reais de internet (resultado fica em cache nesse período) |
| `internet_check.timeout_ms` | `1500` | Timeout por tentativa de conexão TCP a cada alvo |
| `internet_check.require_all_targets` | `false` | `true` = todos os alvos habilitados precisam responder para considerar online; `false` = um já basta |
| `logging.max_size_mb` | `1` | Rotaciona para um novo arquivo de log ao passar desse tamanho |
| `logging.retention_days` | `3` | Apaga arquivos de log com mais de N dias |
| `logging.verbose_requests` | `true` | `true` = loga toda requisição (comportamento original). `false` = loga só o que já é tratado como aviso/erro (`403`, `404`, `405`, `503`, exceções) — respostas esperadas (`200`/`204` em rotas reconhecidas) deixam de gerar linha de log |
| `publish_sensors` | `true` | Publica sensores no Home Assistant (ver abaixo) |

Alvos usados na checagem real de internet (fixos no código, não
editáveis via UI): `8.8.8.8`, `8.8.4.4`, `1.1.1.1`, `1.0.0.1` (IPv4) e
`2001:4860:4860::8888`, `2606:4700:4700::1111` (IPv6), todos na porta
`443`.

## Funcionamento

- A porta 80 precisa estar livre. O servidor tenta abrir IPv4 e IPv6.
  Se IPv6 estiver indisponível, registra um aviso e continua em IPv4.
  A opção features.ipv6 controla os testes de saída, não a escuta HTTP.
- Com filtro ativo, informe um CIDR para cada família permitida.
  Um campo vazio bloqueia aquela família, exceto o /health local.
  Sem filtro, limite o acesso à rede local pelo firewall.
- As opções são verificadas a cada 3 segundos. Uma alteração inválida
  mantém a configuração anterior. Na primeira partida, erros de leitura
  ou validação impedem o início. A limpeza de logs roda a cada hora.
- Os destinos são testados em paralelo. Antes do primeiro resultado,
  as sondas retornam 503. Uma primeira leitura negativa indica offline.
  Após ficar online, uma falha geral dispara nova leitura em 2 segundos.
  A segunda falha confirma a queda. Um sucesso recupera o estado imediatamente.
  Os estados de cada família refletem a última leitura sem essa espera.
- Desligar features.internet_check interrompe novos ciclos e publicações.
  Testes em andamento podem terminar. As sondas passam a indicar sucesso
  e os estados por família ficam nulos no JSON. Religar dispara nova leitura.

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
"ActiveDnsProbeHost"="dns.msftncsi.com"
"ActiveDnsProbeContent"="IP_DO_HA"
```

Para a sonda web IPv6, use `ipv6.msftconnecttest.com` como
`ActiveWebProbeHostV6` e preserve o caminho e o conteúdo da sonda web.

Reinicie o serviço `NlaSvc` (ou a máquina) depois de importar.

Distribua em massa via GPO (Computer Configuration → Preferences →
Windows Settings → Registry) ou script de logon.

### 3. Android

As regras DNS acima atendem às sondas HTTP indicadas. O resultado pode
variar em aparelhos que também exigem validação HTTPS ou usam DNS privado.

## Sensores publicados

Com publish_sensors e features.internet_check ativos, o servidor publica
`sensor.ncsi_internet`, `sensor.ncsi_internet_ipv4` e, se habilitado,
`sensor.ncsi_internet_ipv6`. A publicação ocorre em segundo plano.
Ao desativar, o último estado pode continuar visível sem atualizações.

O bloco `internet` de /health e os atributos do sensor geral incluem
`targets[].latency_ms` (nulo em falhas), `duration_ms`, `last_success`
(horário com fuso), `consecutive_failures` e `downtime_seconds` (desde
a primeira falha após confirmação). O campo `requests` mostra contadores
desde o início do processo. No sensor, esses dados são amostrados a cada ciclo.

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

**Falha ao iniciar** — Confira a configuração e se outro serviço ocupa
a porta 80. Dois servidores não podem compartilhar a mesma escuta.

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
