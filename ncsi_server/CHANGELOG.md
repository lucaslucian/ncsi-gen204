# Changelog

## 1.4.1 — 2026-12-20

- Preserva o prazo das leituras, a duração da indisponibilidade e a espera de confirmação de queda ao recarregar opções.
- Marca sensores desativados como indisponíveis e ignora destinos de teste enquanto a checagem estiver desligada.
- Atende sondas compartilhadas quando apenas ChromeOS está ativo e sinaliza falhas de transporte em `/success.txt` do Firefox.
- Rejeita páginas HTML nos testes HTTP e HTTPS e exige 204 nos caminhos `/generate_204` e `/gen_204`.

## 1.4.0 — 2026-12-20

- Sondas HTTP opcionais para Apple, NetworkManager, Ubuntu, Debian, Fedora, Arch Linux e Firefox.
- Controles para Windows, Windows legado e ChromeOS e contadores por sonda em `/health`.
- Instalação pelo My Home Assistant e exemplos de configuração e testes por domínio.

## 1.3.1 — 2026-12-20

- Retenção de seis horas com limpeza por minuto e teto global de 50 MiB.
- Configuração incompleta preserva a última configuração válida em execução.
- Sondas por família, expiração de resultados e nova tentativa em 10 s quando offline.
- Destinos TCP, HTTP e HTTPS configuráveis e menos publicações repetidas.

## 1.3.0 — 2026-12-20

- HTTP IPv4 e IPv6, /health local, respostas 405 e contadores corrigidos.
- Com filtro ativo, CIDR vazio bloqueia a família correspondente.
- Testes paralelos, confirmação de quedas e métricas no /health e no sensor geral.
- Recarga sem reinício, publicação independente e limpeza horária de logs.
- Testes automatizados em um único workflow.

## 1.2.2 — 2026-08-14

- **Melhoria**: a recarga automática de configuração agora é baseada
  no timestamp de modificação de `/data/options.json` (checagem leve
  via `stat()` a cada ~3s), em vez de reparsear o JSON inteiro a cada
  30s independente de ter mudado algo. Resultado: detecção mais
  rápida (poucos segundos, em vez de até 30s) e menos trabalho
  desperdiçado quando a config não muda.

## 1.2.1 — 2026-08-14

- **Correção de comportamento**: a configuração (`/data/options.json`)
  agora é recarregada automaticamente a cada ~30s, em vez de só ser
  lida uma vez na inicialização. Antes, mudar qualquer opção pela UI
  (incluindo `logging.verbose_requests`) exigia reiniciar o add-on
  manualmente para ter efeito — hoje isso ainda é necessário
  especificamente para `features.internet_check` (`false` → `true`),
  mas todas as outras opções aplicam sozinhas.

## 1.2.0 — 2026-08-14

- **Nova opção**: `logging.verbose_requests` (padrão `true`).
  Desligada, o log passa a registrar só requisições com problema
  (`403`, `404`, `405`, `503`, erros/exceções) em vez de toda
  requisição — reduz bastante o volume em redes com muitos clientes.
  Mensagens de sistema (inicialização, checagem periódica de
  internet, limpeza de log) continuam sendo gravadas normalmente,
  independente dessa opção.

## 1.1.6 — 2026-08-14

- **Correção**: removido o campo `watchdog` do `config.yaml`. O
  linter oficial de add-ons rejeita esse campo por completo agora
  (tanto a forma antiga em string/URL quanto a booleana que havíamos
  colocado na 1.1.5) — `Error: 'watchdog', is obsolete`. O
  `HEALTHCHECK` nativo do `Dockerfile` já é suficiente: o Supervisor
  usa o status de saúde do container automaticamente, sem precisar de
  nenhuma declaração extra no `config.yaml`.

## 1.1.5 — 2026-08-14

- **Mudança de design**: `features.health_endpoint` foi **removido**.
  `/health` agora é sempre servido, independente de configuração.
  Motivo: desde a 1.1.2 o `HEALTHCHECK`/`watchdog` do Supervisor
  depende desse endpoint para decidir se reinicia o add-on; deixar
  isso desligável permitia configurar sem querer um loop de reinício
  (Supervisor reiniciando um add-on saudável só porque `/health`
  sumiu). Se você tinha `health_endpoint: false` configurado, essa
  opção é ignorada a partir desta versão — `/health` volta a
  responder normalmente.
- Adicionado `watchdog: true` no `config.yaml` (estava faltando desde
  a 1.1.2 — o `HEALTHCHECK` existia no Dockerfile, mas nada dizia ao
  Supervisor para agir sobre ele).

## 1.1.4 — 2026-08-14

- **Correção**: `features.ipv6: false` agora realmente exclui os
  alvos IPv6 da checagem de internet (antes, a flag só aparecia no
  log e os alvos IPv6 eram testados de qualquer forma).
- Com `features.ipv6: false`, `sensor.ncsi_internet_ipv6` deixa de
  ser publicado (em vez de publicar sempre "off", o que seria
  enganoso).
- `DOCS.md`: nova seção "Comportamentos importantes" detalhando o
  que acontece com `internet_check`, `ipv6`, `android_check`,
  `health_endpoint` e `subnet_filter` desligados/parcialmente
  configurados.
- `README.md`: aviso de que o projeto é mantido em tempo livre e
  issues podem demorar a serem respondidas.

## 1.1.3 — 2026-08-14

- Corrigido `DeprecationWarning` no log (`logger.warn` → `logger.warning`).
- `/health` reescrito como JSON estruturado e profissional: versão do
  add-on, uptime, timestamp, status detalhado por alvo de checagem de
  internet (nome, IP, família, online/offline), contadores de
  requisições por tipo de endpoint. Antes era um texto simples de 3
  linhas.

## 1.1.2 — 2026-08-14

- **Correção crítica**: removido o `apparmor.txt` customizado. Ele
  bloqueava a execução do `/init` (s6-overlay, usado pelas imagens
  base do Home Assistant), causando o erro
  `/bin/sh: can't open '/init': Permission denied` e o add-on nunca
  subia. O add-on agora usa o perfil AppArmor padrão do Supervisor.

## 1.1.1 — 2026-08-14

- Removido `armv7` de `arch`/`build_from` (arquitetura descontinuada
  desde Home Assistant 2025.12).
- Removido `boot: auto` do `config.yaml` (é o valor padrão, o linter
  do add-on aponta como redundante).
- Substituído o campo `watchdog` (obsoleto) por `HEALTHCHECK` nativo
  do Docker no `Dockerfile`, consultando `/health` a cada 30s.
- Corrigido aviso `DL3006` do hadolint (tag da imagem base já fixada
  via `build.yaml`/`BUILD_FROM`).

## 1.1.0 — 2026-08-14

- Ícone e logo do add-on (aparecem na loja e na aba do add-on).
- `DOCS.md` com a documentação completa (aba **Documentação** do HA);
  `README.md` agora é só uma vitrine curta.
- Perfil AppArmor (`apparmor.txt`) restringindo o que o container pode
  acessar no host.
- Watchdog integrado ao Supervisor via `/health` — reinício automático
  se o servidor parar de responder.

## 1.0.0 — 2026-08-14

Primeira versão pública.

- Servidor NCSI para Windows (`/connecttest.txt`, `/ncsi.txt`, `/redirect`).
- Checagem para Android (`/generate_204`, `/gen_204`).
- Verificação real de internet via Google e Cloudflare (IPv4 e IPv6).
- Endpoint `/health` com status detalhado (geral, IPv4, IPv6).
- Filtro de subnet opcional (IPv4 e IPv6).
- Log em arquivo com rotação por tamanho e retenção configurável.
- Publicação de sensores no Home Assistant (`sensor.ncsi_internet`,
  `_ipv4`, `_ipv6`).
- Todas as funções configuráveis via UI (sem editar JSON manualmente).
- Detecção de porta 80 ocupada antes de subir, com log de erro claro
  em vez de crash silencioso.
