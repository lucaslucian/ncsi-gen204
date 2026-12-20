# NCSI Server

O servidor atende HTTP na porta 80 do Home Assistant. Ele verifica a saída
do próprio servidor. Clientes em outras redes podem ter regras de acesso diferentes.

## Sondas HTTP

Em **Configuração**, ative as opções desejadas em `features`. Na tabela,
cada opção omite esse prefixo. Para testar um domínio, aponte o registro A
local para o IPv4 do Home Assistant. Use AAAA somente se o IPv6 estiver operacional.

| Plataforma | Opção | Domínio ou servidor | Caminho | Sucesso |
|---|---|---|---|---|
| Windows | `windows` | `www.msftconnecttest.com`, `ipv6.msftconnecttest.com` | `/connecttest.txt` | 200, Microsoft Connect Test |
| Windows legado | `windows_legacy` | `www.msftncsi.com` | `/ncsi.txt` | 200, Microsoft NCSI |
| Android | `android_check` | `connectivitycheck.android.com`, `connectivitycheck.gstatic.com` | `/generate_204`, `/gen_204` | 204 |
| ChromeOS | `chromeos` | `connectivitycheck.gstatic.com` | `/generate_204` | 204 |
| Apple | `apple` | `captive.apple.com` | `/hotspot-detect.html` | 200, HTML com Success |
| NetworkManager | `networkmanager` | IP do Home Assistant | `/networkmanager` | 200, NetworkManager is online |
| Ubuntu | `ubuntu` | `connectivity-check.ubuntu.com` | `/` | 204 |
| Debian | `debian` | `network-test.debian.org` | `/nm` | 200, NetworkManager is online |
| Fedora | `fedora` | IP do Home Assistant | `/static/hotspot.txt` | 200, OK |
| Arch Linux | `arch` | `ping.archlinux.org` | `/nm-check.txt` | 200, NetworkManager is online |
| Firefox | `firefox` | `firefox-portal-detection.com` | `/generate_204` | 204 |
| Firefox legado | `firefox` | `detectportal.firefox.com` | `/canonical.html` | 200, HTML de detecção |
| Firefox IPv4 e IPv6 | `firefox` | Ambos os domínios do Firefox | `/success.txt?ipv4` ou `/success.txt?ipv6` | 200, success |

**Padrões.** Windows, Windows legado, Android e ChromeOS vêm ativos.
As demais opções vêm desativadas. Cada rota aceita GET e HEAD.
Os códigos 403, 404, 405 e 503 indicam, respectivamente, rede bloqueada,
sonda desconhecida ou desativada, método inválido e conexão sem confirmação.
O Windows também aceita os caminhos locais `/ncsi/connecttest.txt` e
`/ncsi/ncsi.txt`. A rota `/redirect` responde 204 mesmo sem internet quando
a opção Windows está ativa.

**Android e ChromeOS.** No domínio compartilhado, o servidor usa o
`User-Agent` para reconhecer ChromeOS e Android. Sem identificação,
o contador é `google_shared`. Essas solicitações recebem resposta se
`android_check` ou `chromeos` estiver ativo. Para bloquear as duas
plataformas no domínio compartilhado, desligue ambas as opções.
Esses contadores representam requisições, não dispositivos únicos.

**Firefox.** Quando a família consultada está offline, o servidor encerra
a conexão de `/success.txt` sem enviar uma resposta HTTP. O Firefox usa
o resultado do transporte nessa verificação. As consultas de portal
cativo continuam recebendo 503 em caso de queda.

**Linux.** As respostas de sucesso incluem `X-NetworkManager-Status: online`.
O endereço consultado depende da distribuição e da configuração do cliente.
Evite redirecionar `fedoraproject.org` inteiro, pois isso também afeta o site.
No Fedora, configure a URI do NetworkManager como
`http://IP_DO_HA/static/hotspot.txt` com `response=OK`. Para usar a opção
genérica, configure o arquivo `/etc/NetworkManager/conf.d/90-ncsi.conf`
no cliente e recarregue a configuração do NetworkManager.

```ini
[connectivity]
uri=http://IP_DO_HA/networkmanager
response=NetworkManager is online
```

**DNS e HTTPS.** Várias rotas dependem do domínio no cabeçalho HTTP
`Host`. Acessar somente o IP pode retornar 404. O redirecionamento DNS
também afeta HTTPS, que exige certificado válido do domínio original.
Teste primeiro em um cliente. Se houver falhas de TLS, remova a regra DNS.

**Diagnóstico.** Acesse `http://IP_DO_HA/health` e consulte
`internet.available`, `internet.ipv4`, `internet.ipv6` e `requests`.
O teste local do Docker permanece disponível com o filtro ativo.
Para testar uma sonda habilitada sem mudar o DNS, substitua `IP_DO_HA`
pelo IPv4 do servidor.

```bash
curl -i --resolve captive.apple.com:80:IP_DO_HA http://captive.apple.com/hotspot-detect.html
curl -i --resolve connectivity-check.ubuntu.com:80:IP_DO_HA http://connectivity-check.ubuntu.com/
```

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
| `internet_check.timeout_ms` | `1500` | Tempo limite de cada operação de rede |
| `internet_check.require_all_targets` | `false` | `true` = todos os alvos habilitados precisam responder para considerar online; `false` = um já basta |
| `internet_check.targets` | `""` | Até 12 destinos separados por vírgula. Vazio usa os padrões abaixo. |
| `logging.max_size_mb` | `1` | Rotaciona para um novo arquivo de log ao passar desse tamanho |
| `logging.verbose_requests` | `true` | `true` = loga toda requisição (comportamento original). `false` = loga só o que já é tratado como aviso/erro (`403`, `404`, `405`, `503`, exceções) — respostas esperadas (`200`/`204` em rotas reconhecidas) deixam de gerar linha de log |
| `publish_sensors` | `true` | Publica sensores no Home Assistant (ver abaixo) |

Destinos TCP padrão na porta 443: `8.8.8.8`, `8.8.4.4`, `1.1.1.1`,
`1.0.0.1`, `2001:4860:4860::8888` e `2606:4700:4700::1111`.

Para substituir os padrões, preencha **Destinos de teste**. Um IP simples
testa TCP na porta 443. Uma URL faz GET e exige HTTP 2xx sem seguir
redirecionamentos. Os caminhos terminados em `/generate_204` ou `/gen_204`
exigem 204. Nos demais, o servidor rejeita conteúdo identificado como HTML
ou XHTML para reduzir falsos positivos de portais cativos. Use um destino
de teste que retorne texto simples ou 204. HTTPS valida o certificado para o IP. Use IPs literais,
sem credenciais, parâmetros ou fragmentos. O caminho fica visível no /health.
Exemplo de formato com endereços de documentação que devem ser substituídos:

```text
192.0.2.10, https://192.0.2.20/status, http://[2001:db8::1]/generate_204
```

Com a regra padrão, um destino TCP bem-sucedido pode manter o estado geral
online mesmo com falha HTTP. Para exigir acesso web, use apenas URLs ou
ative a exigência de todos os alvos.

## Arquivos de log

O add-on mantém até seis horas em `/data/ncsi_*.log`. A limpeza roda a cada
minuto e descarta o minuto mais antigo inteiro. O teto total de 50 MiB
pode encurtar esse histórico. A opção antiga `retention_days` é ignorada.
A atualização remove entradas antigas dos arquivos diários existentes.
A retenção do console do Home Assistant é independente.

## Funcionamento

- A porta 80 precisa estar livre. O servidor tenta abrir IPv4 e IPv6.
  Se IPv6 estiver indisponível, registra um aviso e continua em IPv4.
  A opção features.ipv6 controla os testes de saída, não a escuta HTTP.
- Com filtro ativo, informe um CIDR para cada família permitida.
  Um campo vazio bloqueia aquela família, exceto o /health local.
  Sem filtro, limite o acesso à rede local pelo firewall.
- As opções são verificadas a cada 3 segundos. Uma alteração inválida
  mantém a configuração anterior. Na primeira partida, erros de leitura
  ou validação impedem o início. Avisos idênticos de configuração são agrupados.
- Os destinos são testados em paralelo. Antes do primeiro resultado,
  as sondas retornam 503, com a exceção do Firefox descrita acima. Uma primeira leitura negativa indica offline.
  Após ficar online, uma falha geral ou de uma família dispara nova leitura em 2 segundos.
  A segunda falha confirma a queda. Um sucesso recupera o estado imediatamente.
  Após uma queda geral, o intervalo passa a 10 segundos até a recuperação.
- Uma sonda exige estado geral positivo e sucesso da família usada pelo
  cliente. Sem alvos IPv6 ativos, sondas IPv6 recebem 503. Nesse caso,
  remova os registros AAAA das sondas ou configure um alvo IPv6.
- Se a checagem parar de produzir resultados, o estado expira após dois
  intervalos mais o timeout (121,5 s por padrão). O /health indica
  `stale: true` e as sondas indicam falha até a próxima leitura válida.
  Aumentar o intervalo só prolonga a validade de leituras futuras.
- Desligar features.internet_check interrompe novos ciclos e medições.
  Testes em andamento podem terminar. As sondas passam a indicar sucesso
  e os estados por família ficam nulos no JSON. Religar dispara nova leitura.

## Configurando os clientes

### 1. DNS interno

Para as sondas padrão, use apenas os registros necessários na sua rede.
Para Windows legado, inclua também `www.msftncsi.com` apontando para o IPv4 do HA.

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

Somente se escolheu a opção via registro, substitua `IP_DO_HA` pelo IPv4
do servidor e importe o `.reg` nos clientes Windows. As chaves ficam em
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
Ao desligar a publicação ou a checagem, o servidor envia `unavailable`
aos sensores publicados. Ao desligar apenas IPv6, o aviso afeta somente
o sensor IPv6. O arquivo `/data/ncsi_sensors.txt` guarda as chaves dos sensores
publicados a partir da versão 1.4.1, para concluir essa atualização mesmo
após um reinício. Se o Home Assistant estiver inacessível, o servidor tenta
novamente após 60 segundos.

O bloco `internet` de /health e os atributos do sensor geral incluem
`targets[].latency_ms` (nulo em falhas), `duration_ms`, `last_success`
(horário com fuso), `consecutive_failures` e `downtime_seconds` (desde
a primeira falha após confirmação). O campo `requests` mostra contadores
desde o início do processo. A publicação ocorre ao mudar o estado e a cada
cinco minutos se estiver estável. Para métricas de cada ciclo, use /health.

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

Um HTTP 200 em `/health` confirma que o servidor respondeu. Se uma sonda
retornar 503, confira o estado da família de IP do cliente e a última
checagem em `/health`.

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
