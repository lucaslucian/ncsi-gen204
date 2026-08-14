# A versão da imagem base é fixada em build.yaml via BUILD_FROM;
# hadolint não consegue ver isso estaticamente aqui.
ARG BUILD_FROM
# hadolint ignore=DL3006
FROM $BUILD_FROM

RUN apk add --no-cache python3

COPY rootfs /

RUN chmod a+x /usr/bin/ncsi_server.py

# Verificação de saúde nativa do Docker, consultada pelo Supervisor do
# Home Assistant (substitui o antigo campo "watchdog" do config.yaml,
# que está obsoleto). Como o container roda em host_network, localhost
# aponta direto para a porta 80 exposta pelo servidor.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python3 -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:80/health', timeout=3)" || exit 1

CMD [ "python3", "/usr/bin/ncsi_server.py" ]
