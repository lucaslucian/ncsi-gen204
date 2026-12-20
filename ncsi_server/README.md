# NCSI Server

Sondas HTTP de conectividade para Windows, Android, ChromeOS, Apple, Linux e Firefox.

## Primeiros passos

1. Confirme que a porta **80/TCP** do Home Assistant está livre e clique em **Instalar**.
2. Em **Configuração**, selecione as sondas. Windows, Android e ChromeOS vêm ativos.
3. Inicie o aplicativo e abra `http://IP_DO_HA/health` com o endereço do Home Assistant.
4. Na aba **Documentação**, consulte **Sondas HTTP** e configure o DNS local dos clientes.

O servidor verifica a conexão por IPv4 e IPv6. As sondas HTTPS dos clientes continuam dependendo dos servidores originais.
