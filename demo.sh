#!/usr/bin/env bash


cd "$(dirname "$0")" || exit 1
sed -i 's/\r$//' ips.sh 2>/dev/null
source ./ips.sh

ip_de() {
    case "$1" in
        vaijunto) echo "$IP_VAIJUNTO" ;;
        empresab) echo "$IP_B" ;;
        empresac) echo "$IP_C" ;;
        *) echo "empresa desconhecida: $1 (use vaijunto, empresab ou empresac)" >&2; exit 1 ;;
    esac
}

outras() {
    for empresa in vaijunto empresab empresac; do
        [ "$empresa" != "$1" ] && echo "$empresa"
    done
}

precisa_da_empresa() {
    [ -n "$1" ] || { echo "falta dizer a empresa: vaijunto, empresab ou empresac" >&2; exit 1; }
    ip_de "$1" > /dev/null || exit 1
}

estado_dos_nos() {
    for empresa in vaijunto empresab empresac; do
        printf "%-9s " "$empresa"
        curl -s -m 2 "http://$(ip_de "$empresa"):7001/estado" \
            | sed -E 's/.*"altura":([0-9]+).*"ultimo_hash":"(.{16}).*/bloco \1   ultimo hash \2.../' \
            | grep . || echo "fora do ar"
    done
}

subir() {
    precisa_da_empresa "$1"
    [ -f rede/genesis.json ] || { echo "falta a pasta rede/ (bash demo.sh rede, num PC só, e copie para os outros)"; exit 1; }
    docker image inspect consorcio > /dev/null 2>&1 || docker build -t consorcio .

    local nos="" pares="" blockchain="http://$(ip_de "$1"):7001"
    for outra in $(outras "$1"); do
        nos="$nos${nos:+,}$outra=http://$(ip_de "$outra"):7001"
        pares="$pares${pares:+,}$outra=http://$(ip_de "$outra"):5001"
        blockchain="$blockchain,http://$(ip_de "$outra"):7001"
    done

    docker rm -f "no-$1" "$1" > /dev/null 2>&1
    docker run -d --name "no-$1" -p 7001:7001 -v "no_$1:/dados" -v "$(pwd)/rede:/app/rede" \
        -e EMPRESA="$1" -e PORTA=7001 -e NOS="$nos" consorcio python -m blockchain.no > /dev/null
    docker run -d --name "$1" -p 5001:5001 -v "$1_dados:/dados" -v "$(pwd)/rede:/app/rede" \
        -e EMPRESA="$1" -e PARES="$pares" -e BLOCKCHAIN="$blockchain" consorcio > /dev/null

    echo "subindo o no e o servidor da $1..."
    for _ in $(seq 20); do
        curl -s -m 1 "http://localhost:7001/estado" > /dev/null && break
        sleep 0.5
    done
    docker ps --filter "name=$1" --format "  {{.Names}}: {{.Status}}"
    echo
    estado_dos_nos
}

adulterar() {
    precisa_da_empresa "$1"
    local desde
    desde=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    case "$2" in
        rodando)
            docker exec "no-$1" python -m blockchain.adulterar /dados
            echo "esperando o no perceber..."
            sleep 5
            ;;
        parado)
            docker stop "no-$1" > /dev/null
            echo "no da $1 parado"
            docker run --rm -v "no_$1:/dados" consorcio python -m blockchain.adulterar /dados
            docker start "no-$1" > /dev/null
            echo "no da $1 ligado de novo"
            sleep 6
            ;;
        *) echo "use: bash demo.sh adulterar EMPRESA rodando|parado"; exit 1 ;;
    esac
    echo
    echo "o que o no escreveu no log:"
    docker logs --since "$desde" "no-$1" 2>&1 | grep -E "adulterado|restaurado|recusado|invalido"
    echo
    estado_dos_nos
}

case "$1" in
    rede)
        docker image inspect consorcio > /dev/null 2>&1 || docker build -t consorcio .
        docker run --rm -v "$(pwd)/rede:/app/rede" consorcio python -m blockchain.gerar_rede vaijunto empresab empresac
        [ -n "$SUDO_USER" ] && chown -R "$SUDO_USER" rede
        chown -R "$(id -un)" rede 2>/dev/null
        ;;
    imagem)
        docker build -t consorcio .
        ;;
    subir)
        subir "$2"
        ;;
    estado)
        estado_dos_nos
        ;;
    blocos)
        precisa_da_empresa "$2"
        docker exec "no-$2" python -m blockchain.ver_cadeia /dados $3
        ;;
    log)
        precisa_da_empresa "$2"
        docker logs -f "no-$2"
        ;;
    passageiro|motorista)
        precisa_da_empresa "$2"
        docker run -it --rm -e EMPRESA_URL="http://$(ip_de "$2"):5001" consorcio python -m "clientes.$1"
        ;;
    datas)
        echo "HOJE, daqui a 1 hora:  $(date -d '+1 hour' '+%d/%m/%Y %H:%M')"
        echo "DAQUI A 2 DIAS:        $(date -d '+2 days' '+%d/%m/%Y') (hora: 10:00)"
        ;;
    auditoria)
        shift
        docker run --rm -v "$(pwd)/rede:/app/rede" -e BLOCKCHAIN="$NOS_TODOS" consorcio \
            python -m blockchain.auditoria "$@"
        ;;
    adulterar)
        adulterar "$2" "$3"
        ;;
    derrubar)
        precisa_da_empresa "$2"
        docker kill "no-$2" > /dev/null && echo "no da $2 derrubado"
        estado_dos_nos
        ;;
    religar)
        precisa_da_empresa "$2"
        docker start "no-$2" > /dev/null && echo "no da $2 ligado; buscando os blocos que perdeu..."
        sleep 4
        estado_dos_nos
        ;;
    testes)
        docker run --rm consorcio python -m testes.testes_blockchain $2
        docker run --rm consorcio python -m testes.testes_reservas $2
        ;;
    limpar)
        precisa_da_empresa "$2"
        docker rm -f "no-$2" "$2" > /dev/null 2>&1
        docker volume rm "no_$2" "$2_dados" > /dev/null 2>&1
        echo "contêineres e dados da $2 apagados (a rede/ continua)"
        ;;
    *)
        cat <<'AJUDA'
uso: bash demo.sh COMANDO

  rede                       cria a rede/ (uma vez, num PC só; depois copie para os outros)
  imagem                     monta a imagem consorcio
  subir EMPRESA              sobe o no e o servidor desta empresa neste PC
  estado                     altura e ultimo hash dos 3 nos
  blocos EMPRESA [N]         a pasta do no e os blocos guardados nela (N: um bloco inteiro)
  log EMPRESA                log do no ao vivo (Ctrl+C sai)
  passageiro EMPRESA         abre o cliente do passageiro nessa empresa
  motorista EMPRESA          abre o cliente do motorista nessa empresa
  datas                      as datas para publicar caronas
  auditoria cadeia
  auditoria usuario ENDERECO
  auditoria reserva CODIGO
  adulterar EMPRESA rodando  adultera a copia do no com ele ligado
  adulterar EMPRESA parado   desliga o no, adultera e liga de novo
  derrubar EMPRESA           derruba o no
  religar EMPRESA            liga o no de novo
  testes [FILTRO]            os 18 testes automaticos
  limpar EMPRESA             apaga os conteineres e os dados desta empresa

EMPRESA: vaijunto, empresab ou empresac
AJUDA
        ;;
esac
