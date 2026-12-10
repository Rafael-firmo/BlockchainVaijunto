# IPs dos PCs da apresentacao. Edite uma vez, antes de copiar a pasta para os
# outros PCs. Depois, em cada terminal aberto na pasta do projeto: source ips.sh
# (o IP de um PC aparece com: hostname -I)

export IP_VAIJUNTO=172.16.103.12
export IP_B=172.16.103.11
export IP_C=172.16.103.13

export NOS_TODOS=http://$IP_VAIJUNTO:7001,http://$IP_B:7001,http://$IP_C:7001
