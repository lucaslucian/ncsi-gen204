# NCSI Server para Home Assistant

[![Validar NCSI](https://github.com/lucaslucian/ncsi-gen204/actions/workflows/build.yaml/badge.svg)](https://github.com/lucaslucian/ncsi-gen204/actions/workflows/build.yaml)

Responde localmente às sondas HTTP do Windows e do Android. Por padrão,
o servidor verifica a conexão com Google e Cloudflare antes de indicar
acesso à internet.

## Instalação

1. Confira se a porta TCP 80 do Home Assistant está livre e se você pode editar o DNS local.
2. Na loja de add-ons, abra **⋮ → Repositórios** e adicione
   `https://github.com/lucaslucian/ncsi-gen204`.
3. Instale **NCSI Server** em um host amd64 ou aarch64.
4. Em **Configuração**, defina as redes permitidas e ative o filtro para restringir o acesso.
   Com o filtro ativo, CIDR vazio bloqueia a respectiva família de IP.
5. Inicie o add-on e acesse `http://IP_DO_HA/health` de uma rede permitida.

## Configuração dos clientes

Aponte `www.msftconnecttest.com`, `connectivitycheck.gstatic.com` e
`connectivitycheck.android.com` para o IPv4 do Home Assistant no DNS interno.
Para o Windows, confira também a [sonda DNS e as opções de IPv6](ncsi_server/DOCS.md#configurando-os-clientes).

## Verificação

- `/connecttest.txt` deve retornar **Microsoft Connect Test**.
- `/generate_204` deve retornar **204** sem conteúdo.
- `/health` mostra o estado da rede, as latências e as requisições.

Os arquivos locais guardam até **6 horas de logs** (50 MiB no total).
Em **Destinos de teste**, use IPs ou URLs com IP literal para substituir
os destinos padrão. Configure ao menos um destino por família de IP usada.

O código 503 indica que a conexão ainda não foi confirmada. Em uma rede
isolada, desligue `features.internet_check` se quiser que as sondas
indiquem conexão mesmo sem saída para a internet.

[Configuração, sensores e diagnóstico](ncsi_server/DOCS.md) · [Histórico](ncsi_server/CHANGELOG.md) · [Relatar problema](https://github.com/lucaslucian/ncsi-gen204/issues)

## Licença

Use, modifique e distribua livremente. Sem garantias — teste antes de
aplicar em produção.

---

*Este projeto foi desenvolvido com o auxílio de IA (Claude, da Anthropic).*
