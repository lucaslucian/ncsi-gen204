# Changelog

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
