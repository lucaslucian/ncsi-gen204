# NCSI Server

Sondas HTTP de conectividade para Windows, Android, ChromeOS, Apple, Linux e Firefox.

## Primeiros passos

1. Confirme que a porta **80/TCP** do Home Assistant está livre e clique em **Instalar**.
2. Em **Configuração**, selecione as sondas. Windows, Android e ChromeOS vêm ativos.
3. Inicie o aplicativo e abra `http://IP_DO_HA/health` com o endereço do Home Assistant.
4. Configure o DNS conforme a tabela abaixo. Para exemplos de teste, abra a aba **Documentação**.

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
