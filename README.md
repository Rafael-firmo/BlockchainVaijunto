# VaiJunto Consórcio · Problema 3

Cada empresa roda o seu servidor, como no Problema 2, e agora também um **nó** de
uma blockchain feita para o consórcio (pasta `blockchain/`). Dinheiro e reputação
dos usuários ficam nessa blockchain: um bloco só entra com a assinatura da maioria
das empresas, então nenhuma empresa sozinha muda um saldo ou apaga uma avaliação.

Este README tem duas partes:

- **Parte 1** segue os 11 itens do barema: o que foi feito, onde está no código e
  como demonstrar.
- **Parte 2** é o passo a passo para subir tudo no laboratório (Linux, 3 PCs), com os
  comandos prontos para copiar e colar, e o roteiro da apresentação.

A especificação da API está em [docs/API.md](docs/API.md).

## As pastas

| Pasta | O que tem |
|---|---|
| `empresa/` | o servidor de cada empresa: busca, reservas com 2PC, cancelamentos (o Problema 2). `reservas.py` é onde a reserva encontra a blockchain (`cobrar`) |
| `blockchain/` | a blockchain do consórcio: regras, blocos, votação entre os nós, o nó, a auditoria |
| `clientes/` | os clientes de terminal (passageiro e motorista) e a carteira, que guarda a chave do usuário |
| `testes/` | os testes e o simulador de carga |
| `docs/` | a API |

---

# Parte 1 · Os itens do barema

## 1. Arquitetura e plataforma

```
 PC da vaijunto                 PC da empresab                 PC da empresac
 ┌────────────────────┐         ┌────────────────────┐         ┌────────────────────┐
 │ empresa vaijunto   │◄──2PC──►│ empresa empresab   │◄──2PC──►│ empresa empresac   │  porta 5001
 │ (empresa/)         │         │                    │         │                    │
 │        │ conexao.py│         │        │           │         │        │           │
 │        ▼           │         │        ▼           │         │        ▼           │
 │ nó vaijunto        │◄──────► │ nó empresab        │◄──────► │ nó empresac        │  porta 7001
 │ (blockchain/no.py) │consenso │                    │consenso │                    │
 └────────────────────┘         └────────────────────┘         └────────────────────┘
```

- **Os nós:** três, um por empresa. Cada empresa opera o seu nó, num contêiner
  próprio, no seu PC. Todos guardam a mesma cadeia e participam da votação de cada
  bloco. Quem são as empresas (e as chaves que validam os blocos) está no
  `rede/genesis.json`.
- **Integração com o ledger:** os assentos continuam no servidor de cada empresa
  (2PC do Problema 2). Dinheiro e reputação ficam na blockchain. O servidor fala com
  os nós por `blockchain/conexao.py`: manda transações, espera elas entrarem num bloco
  e consulta saldos, reservas e reputação. A variável `BLOCKCHAIN` lista os nós, o da
  própria empresa primeiro; se ele cair, a empresa usa o próximo.
- **Plataforma: implementação própria**, em Python, só com o que o problema pede
  (cerca de 1300 linhas em `blockchain/`). Da biblioteca vem apenas a criptografia
  (Ed25519 da `cryptography` e SHA-256 do `hashlib`), que não se implementa na mão.
  Uma primeira versão com Hyperledger Besu funcionou, mas precisava de 4 nós para
  tolerar uma queda, levava cerca de 3 s por reserva e era difícil de explicar por
  dentro; a nossa usa 3 nós e leva cerca de 0,6 s.
- **Rede permissionada (de consórcio):** só as empresas listadas no genesis assinam
  blocos. Usuários não validam nada: só assinam as próprias transações. Os
  participantes são conhecidos e respondem pelo que assinam, então não há mineração e
  um bloco fica definitivo assim que a maioria assina.

## 2. Consenso e disponibilidade

- **Mecanismo:** uma votação Paxos por altura (`blockchain/consenso.py`).
  1. O proponente pede a todos: "posso propor o bloco N com a cédula
     [rodada, eu]?". Quem não prometeu uma cédula maior promete esta (e grava no
     disco).
  2. Com a promessa da maioria, ele propõe o bloco. Se alguém já tinha aceitado um
     bloco nessa altura, ele é obrigado a repetir esse bloco. Quem aceita confere o
     bloco e devolve a assinatura do hash.
  3. Com a assinatura da maioria, o bloco está fechado e vai para todos.
- **Ordem das transações:** é a ordem dentro dos blocos, e os blocos vêm um depois
  do outro (o bloco N aponta para o hash do N−1). Como só existe um bloco por altura,
  todos os nós aplicam as mesmas transações na mesma ordem e chegam ao mesmo estado.
- **Quem propõe:** cada altura tem um nó "da vez"; se ele não fechar o bloco em 2 s,
  o próximo assume. Não existe nó chefe.
- **Quantos podem falhar:** com 3 nós a maioria é 2, então **1 nó pode cair** sem
  parar a rede. Com 2 fora, nenhum bloco novo é fechado (nada é corrompido; as
  operações voltam quando a maioria volta).
- **Quando um nó volta:** ele confere o próprio arquivo bloco a bloco
  (`Cadeia.carregar_do_disco`) e busca nos outros os blocos que perdeu
  (`No.sincronizar`, a cada 0,5 s), conferindo cada um antes de guardar.
- **Demonstrar:** `bash demo.sh derrubar empresac` e `religar` (Parte 2). Teste: `teste_no_cai_e_a_rede_continua`.

## 3. Imutabilidade e adulteração

Um bloco só é aceito se (`Cadeia.problema_no_bloco_fechado`):

1. aponta para o hash do último bloco da cadeia;
2. o hash dele bate com o conteúdo;
3. tem a assinatura da maioria das empresas sobre esse hash;
4. cada transação tem assinatura válida do autor e passa nas regras.

Mudar um registro confirmado muda o hash do bloco (quebra o 2 ou o elo do bloco
seguinte). Recalcular os hashes não adianta: as assinaturas das outras empresas e a do
autor da transação foram feitas sobre os dados antigos, e ninguém tem as chaves
delas. Não existe nenhuma regra que apague ou edite um registro.

| Adulteração | O que a rede faz | No log do nó |
|---|---|---|
| Arquivo do nó editado com ele **parado** | ao subir, ele descarta a partir do primeiro bloco ruim e busca os verdadeiros nos outros | `historico local adulterado no bloco N (...)` |
| Arquivo editado com o nó **rodando** | em até 3 s ele restaura o arquivo a partir da memória, que já foi conferida | `o arquivo da cadeia foi alterado com o no rodando; restaurado` |
| Um nó tenta **empurrar** um bloco que só ele assinou | os outros recusam | `bloco recusado: sem a assinatura da maioria das empresas` |
| Um nó **manda blocos falsos** para quem está sincronizando | quem recebe confere e ignora | `o no X mandou um bloco invalido (...); ignorado` |

`blockchain/adulterar.py` faz a adulteração "esperta": multiplica por 1000 uma emissão
de créditos e recalcula os hashes de todos os blocos seguintes.

**Demonstrar:** `bash demo.sh adulterar empresab rodando` e `... parado` (Parte 2). Teste: `teste_no_adulterado_e_recusado`.

## 4. Moeda digital e gasto duplo

- **Unidade:** crédito, inteiro; 1 crédito = R$ 0,01.
- **Emissão:** só empresas emitem (transação `emitir`, assinada pela empresa). Isso
  acontece quando o usuário compra créditos ("recarregar créditos" no cliente,
  `POST /api/recarga`; o pagamento em dinheiro é simulado).
- **Posse:** o saldo pertence ao **endereço** do usuário (a chave pública dele), não
  à empresa. Só quem tem a chave privada movimenta esse saldo.
- **Transferência:** transação `transferir {para, valor}`, assinada pelo dono
  ("transferir créditos" no cliente). Pagamentos de reserva e devoluções também são
  movimentações registradas em transações (seção 5).
- **Modelo de saldos:** modelo de **contas** (como o Ethereum), não de moedas soltas
  (como o Bitcoin). O saldo não é guardado como verdade: é o resultado de aplicar todas
  as transações, em ordem, desde o primeiro bloco (`blockchain/regras.py`). Por isso a
  auditoria consegue mostrar de onde veio cada centavo (seção 9).
- **Gasto duplo,** em quatro camadas:
  1. a regra confere o saldo antes de debitar (`saldo insuficiente`);
  2. o nó confere a transação contra o saldo **e** as transações pendentes, então o
     segundo gasto do mesmo saldo é recusado antes mesmo de virar bloco;
  3. o consenso dá uma ordem única às transações: a segunda é sempre avaliada com o
     saldo já gasto pela primeira;
  4. a mesma transação enviada duas vezes tem o mesmo hash e só conta uma vez.
- **Teste:** `teste_gasto_duplo` (dois pagamentos ao mesmo tempo com saldo para um só).

## 5. Pagamento do itinerário

1. **Comprometer na confirmação.** O passageiro assina `travar` com o itinerário
   inteiro: código da reserva, cada trecho (origem, destino, empresa), o motorista e o
   valor de cada trecho e a hora da partida. O total sai do saldo dele e fica preso na
   reserva (situação `TRAVADA`), sem estar no saldo de ninguém.
2. **Consistente com a reserva atômica.** A empresa coordenadora faz a fase 1 do 2PC
   (segura os assentos), confere se o pagamento assinado bate com os trechos seguros
   (passageiro logado, motoristas, valores, itinerário e partida) e só então manda o
   `travar` para a blockchain. A decisão do 2PC só é COMMIT se o pagamento entrou num
   bloco; se ele for recusado, é ABORT e os assentos são soltos
   (`Reservas.reservar` e `Reservas.cobrar`, em `empresa/reservas.py`).
3. **Se a empresa cair no meio** (ou perder a resposta do nó), ela não sabe se o
   pagamento entrou. Ela manda um `anular {codigo}`: o que entrar primeiro na
   blockchain decide. Pagamento primeiro → o anular é recusado → COMMIT. Anular
   primeiro → o pagamento passa a ser recusado → ABORT. Nunca as duas coisas
   (`Reservas.resolver_pagamento`).
4. **Liberação no fim da viagem.** Cada motorista manda `concluir` quando termina o
   trecho dele (ou `registrar_ausencia`, se o passageiro não apareceu). Enquanto faltar
   algum, o dinheiro continua preso. Quando o último conclui, a reserva vira `PAGA` e
   todos recebem **de uma vez**. Depois que algum motorista concluiu, a reserva não pode
   mais ser cancelada.
5. **Divisão entre empresas.** Cada motorista recebe exatamente o valor do seu trecho,
   não importa de qual empresa ele seja (`Estado.dividir_entre_motoristas`).

Testes: `teste_viagem_completa_e_reputacao`, `teste_coordenadora_cai_antes_do_pagamento`,
`teste_coordenadora_cai_depois_do_pagamento`.

## 6. Regras de cancelamento

As regras estão em `blockchain/regras.py` e todo nó as executa igual:

| Quem cancela | Com 24 h ou mais de antecedência | Com menos de 24 h |
|---|---|---|
| Passageiro (`cancelar`) | devolve tudo | metade fica com os motoristas (cada um na proporção do seu trecho), metade volta, e um **cancelamento tardio** entra na reputação do passageiro |
| Motorista (`desistir`) | o passageiro recebe tudo | o passageiro recebe tudo, e um **cancelamento tardio** entra na reputação do motorista |

- **Como decide o prazo:** compara a partida gravada no `travar` com o **horário do
  bloco** que contém o cancelamento: `partida − horário do bloco < 24 h` é tardio.
  Todos os nós usam o mesmo horário (o do bloco), então todos chegam à mesma decisão.
  Um nó recusa bloco com horário mais de 5 min no futuro ou anterior ao bloco de antes.
- O passageiro não cancela depois da partida nem depois que algum motorista concluiu a
  viagem, e uma reserva `PAGA` não é mais cancelada.
- A empresa primeiro manda o cancelamento para a blockchain e só depois devolve os
  assentos (2PC). Se cair no meio, tentar de novo funciona.
- Teste: `teste_cancelamento_tardio`, `teste_cancelar_com_antecedencia_devolve_tudo`.

## 7. Reputação

| Registro | Como entra | Quem assina |
|---|---|---|
| Avaliação (nota 1 a 5 e comentário) | `avaliar`, só depois da viagem `PAGA`, só entre quem viajou junto, uma vez por pessoa por viagem | quem avalia |
| Ausência no embarque | `registrar_ausencia`, quando o motorista encerra a viagem | o motorista |
| Cancelamento tardio | automático, pela regra de cancelamento | quem cancelou |
| Denúncia | `denunciar`, entre participantes da viagem | quem denuncia |

- Tudo fica ligado ao **endereço do usuário**, só é acrescentado (não existe regra de
  apagar ou editar) e é público: aparece na busca, ao lado de cada motorista, e na
  auditoria.
- **Mudança de empresa:** a chave do usuário sai do usuário e da senha, então a mesma
  pessoa tem o mesmo endereço em qualquer empresa e leva todo o histórico junto. E
  como um documento (CPF) só pode estar ligado a uma chave, criar outra conta para
  começar do zero é recusado (`esse documento ja tem cadastro com outra chave`).
- Teste: `teste_viagem_completa_e_reputacao` e `teste_cancelamento_tardio`.

## 8. Identidade e assinatura

- **Toda operação de valor ou de reputação é uma transação assinada** (Ed25519) com
  o campo `autor` (a chave pública de quem assinou). A regra confere a assinatura e usa
  o `autor` como quem está agindo (`blockchain/chaves.py`, `Estado.aplicar`).
- **Identidade do usuário:** criada no cliente (`clientes/carteira.py`), a partir do
  usuário e da senha, com scrypt. No primeiro acesso a uma empresa, o usuário assina um
  texto de cadastro (prova que tem a chave) e a empresa registra na blockchain o
  endereço ligado ao **hash** do documento (o CPF não fica público).
- **Onde ficam as chaves privadas:**
  - do usuário: em lugar nenhum. É recalculada no cliente a cada login e nunca sai
    dele; o servidor recebe só um resumo da senha, com o qual não consegue recriar a
    chave.
  - das empresas: `rede/chaves/<empresa>.key`, criadas por `blockchain/gerar_rede.py`.
    No laboratório a pasta vai inteira para os 3 PCs por simplicidade; em produção cada
    empresa guardaria só a sua.
- **O que isso impede:**

| Tentativa | Por que falha |
|---|---|
| Gastar créditos alheios | `transferir` e `travar` debitam o **autor**; sem a chave dele não há como assinar |
| Reservar em nome de outro | a empresa confere que o pagamento foi assinado pelo usuário logado (`o pagamento nao foi assinado por voce`) |
| Avaliar se passando por outro passageiro | a avaliação é assinada; a regra exige que o autor tenha participado da viagem e avalia uma vez só |
| Mandar pela empresa uma transação de outra pessoa | `403 a transacao nao foi assinada por voce` |
| Alterar uma transação no caminho | `assinatura invalida` |

- Teste: `teste_ninguem_age_no_lugar_de_outro`.

## 9. Auditoria

`blockchain/auditoria.py` não fala com nenhum servidor de empresa. Ele baixa a cadeia de
um nó, confere tudo sozinho (elo, hash, assinaturas da maioria e cada transação),
recalcula o estado do zero e compara o último bloco com os outros nós. Só precisa do
`genesis.json`, que é público.

| Comando | Mostra |
|---|---|
| `cadeia` | quantos blocos conferiu e se os nós têm o mesmo último bloco |
| `usuario ENDERECO` | saldo, **histórico do saldo** (cada emissão, pagamento, devolução, transferência e recebimento, com o bloco e quem assinou), reputação e reservas |
| `reserva CODIGO` | o **itinerário** (trechos, empresas, motoristas, valores) e quem assinou cada passo |

Exemplo (resumido):

```
usuario b7bd3c77...
  saldo: R$ 100.00
  historico do saldo:
    bloco 6: emitir      +200.00  saldo 200.00  (assinado por empresa vaijunto)
    bloco 9: travar       -95.00  saldo 105.00  (assinado por b7bd3c7741e6...)
    bloco 10: transferir   -5.00  saldo 100.00  (assinado por b7bd3c7741e6...)
  reservas:
    bfd3ebb5...  Salvador -> Feira de Santana -> Vitoria da Conquista -> Montes Claros  TRAVADA  R$ 95.00

reserva bfd3ebb5...: TRAVADA
  itinerario:
    Salvador -> Feira de Santana (vaijunto), motorista 72f3ba0f...: R$ 20.00
    Feira de Santana -> Vitoria da Conquista (empresab), motorista 8c01739c...: R$ 35.00
    Vitoria da Conquista -> Montes Claros (empresac), motorista 334dfad3...: R$ 40.00
  historico (quem assinou cada passo):
    bloco 9: travar assinado por b7bd3c7741e6...
```

O endereço de um usuário aparece em "carteira e reputação" no cliente, e o código de uma
reserva aparece em "minhas reservas". **Demonstrar:** `bash demo.sh auditoria ...` (Parte 2). Teste:
`teste_auditoria_sem_as_empresas` (roda com todas as empresas desligadas).

## 10. Testes

Os testes sobem sozinhos 3 nós e 3 empresas (portas locais), com uma rede nova a cada
teste, e no fim conferem as regras do 2PC (nenhum assento retido, nenhuma reserva
confirmada numa empresa e abortada em outra).

| Foco do barema | Testes |
|---|---|
| Gasto duplo | `teste_gasto_duplo`, `teste_ninguem_age_no_lugar_de_outro` (repetição da mesma transação) |
| Pagamento do itinerário | `teste_viagem_completa_e_reputacao`, `teste_reserva_entre_tres_empresas`, `teste_coordenadora_cai_antes_do_pagamento`, `teste_coordenadora_cai_depois_do_pagamento`, `teste_cancelamento_tardio`, `teste_cancelar_com_antecedencia_devolve_tudo` |
| Adulteração de histórico | `teste_no_adulterado_e_recusado` (parado, rodando e bloco sem maioria) |
| Falha de nós | `teste_no_cai_e_a_rede_continua` |
| Identidade | `teste_ninguem_age_no_lugar_de_outro` |
| Auditoria | `teste_auditoria_sem_as_empresas` |
| 2PC do Problema 2, agora pagando | os 10 testes de `testes/testes_reservas.py` (disputa pelo último assento, quedas da coordenadora e dos participantes, carga, cancelamentos) |

Como executar: `bash demo.sh testes` (Parte 2).

## 11. Emulação

- Uma imagem Docker só (`consorcio`) serve para os nós, os servidores, os clientes, a
  auditoria e os testes.
- Em cada PC do laboratório rodam **dois contêineres**: o nó da empresa
  (`python -m blockchain.no`, porta 7001) e o servidor da empresa (porta 5001). Os
  dados de cada um ficam num volume Docker, que sobrevive a `docker kill`.
- A pasta `rede/` (genesis e chaves) é criada uma vez e copiada para os 3 PCs.
- **Interromper um nó:** `docker kill no-empresab` e, para voltar, `docker start no-empresab`
  (`bash demo.sh derrubar`, Parte 2).
- **Adulterar um nó:** `docker exec no-empresab python -m blockchain.adulterar /dados`
  (rodando) ou, com ele parado, pelo volume (`bash demo.sh adulterar`, Parte 2).
- Os comandos completos estão na Parte 2. Para testar tudo num PC só:
  `docker compose up --build`.

---

# Parte 2 · No laboratório (Linux, 3 PCs)

Cada PC é uma empresa e roda **dois contêineres**: o nó da blockchain (porta 7001) e o
servidor da empresa (porta 5001).

| PC | Empresa |
|---|---|
| PC 1 | `vaijunto` |
| PC 2 | `empresab` |
| PC 3 | `empresac` |

> O `demo.sh` só roda no **Linux, com os 3 PCs** do laboratório. Para ensaiar num PC
> só, no Windows ou no Linux, use a seção 7, no fim.

Cada passo abaixo tem duas formas, que fazem a mesma coisa:
- **atalho:** `bash demo.sh ...`, mais curto para digitar na hora;
- **docker:** o comando completo que o atalho roda por baixo.

Tudo é rodado **na pasta do projeto**. Para os comandos `docker`, rode antes
`source ips.sh` em cada terminal (o `demo.sh` já faz isso sozinho). Se o Docker pedir
permissão (`permission denied`), coloque `sudo` na frente.

## 1. Preparar (uma vez)

**Em cada PC**, copie o projeto do pendrive para a pasta pessoal e entre nela:

```bash
cp -r /media/$USER/*/consorcio ~/ && cd ~/consorcio     # ajuste o caminho do pendrive
hostname -I                  # o IP deste PC é o primeiro número
```

**Num PC só**, coloque os 3 IPs no `ips.sh` e copie o arquivo para os outros dois:

```bash
export IP_VAIJUNTO=172.16.103.12
export IP_B=172.16.103.11
export IP_C=172.16.103.13
```

**Em cada PC**, confira:

```bash
docker ps                    # tem que responder (com sudo, se pedir)
date                         # os 3 PCs com a mesma hora (diferença de até 5 min)
sudo ufw allow 5001/tcp && sudo ufw allow 7001/tcp
```

**A rede** (o `genesis.json` e as chaves das empresas) é uma só para os 3 PCs. Se ela
não veio pronta no pendrive, crie no PC 1 e copie a pasta `rede/` para os outros:

```bash
# atalho
bash demo.sh rede

# docker
docker build -t consorcio .
docker run --rm -v "$(pwd)/rede:/app/rede" consorcio python -m blockchain.gerar_rede vaijunto empresab empresac
sudo chown -R $USER rede       # a pasta nasce como root; isso deixa copiar sem sudo
```

## 2. Subir

**A imagem**, em cada PC (o atalho `subir` já faz isso na primeira vez):

```bash
docker build -t consorcio .
```

**O nó e o servidor**, em cada PC, com a empresa daquele PC.

PC 1:

```bash
# atalho
bash demo.sh subir vaijunto

# docker
docker run -d --name no-vaijunto -p 7001:7001 -v no_vaijunto:/dados -v "$(pwd)/rede:/app/rede" -e EMPRESA=vaijunto -e PORTA=7001 -e NOS=empresab=http://$IP_B:7001,empresac=http://$IP_C:7001 consorcio python -m blockchain.no
docker run -d --name vaijunto -p 5001:5001 -v vaijunto_dados:/dados -v "$(pwd)/rede:/app/rede" -e EMPRESA=vaijunto -e PARES=empresab=http://$IP_B:5001,empresac=http://$IP_C:5001 -e BLOCKCHAIN=http://$IP_VAIJUNTO:7001,http://$IP_B:7001,http://$IP_C:7001 consorcio
```

PC 2:

```bash
# atalho
bash demo.sh subir empresab

# docker
docker run -d --name no-empresab -p 7001:7001 -v no_empresab:/dados -v "$(pwd)/rede:/app/rede" -e EMPRESA=empresab -e PORTA=7001 -e NOS=vaijunto=http://$IP_VAIJUNTO:7001,empresac=http://$IP_C:7001 consorcio python -m blockchain.no
docker run -d --name empresab -p 5001:5001 -v empresab_dados:/dados -v "$(pwd)/rede:/app/rede" -e EMPRESA=empresab -e PARES=vaijunto=http://$IP_VAIJUNTO:5001,empresac=http://$IP_C:5001 -e BLOCKCHAIN=http://$IP_B:7001,http://$IP_VAIJUNTO:7001,http://$IP_C:7001 consorcio
```

PC 3:

```bash
# atalho
bash demo.sh subir empresac

# docker
docker run -d --name no-empresac -p 7001:7001 -v no_empresac:/dados -v "$(pwd)/rede:/app/rede" -e EMPRESA=empresac -e PORTA=7001 -e NOS=vaijunto=http://$IP_VAIJUNTO:7001,empresab=http://$IP_B:7001 consorcio python -m blockchain.no
docker run -d --name empresac -p 5001:5001 -v empresac_dados:/dados -v "$(pwd)/rede:/app/rede" -e EMPRESA=empresac -e PARES=vaijunto=http://$IP_VAIJUNTO:5001,empresab=http://$IP_B:5001 -e BLOCKCHAIN=http://$IP_C:7001,http://$IP_VAIJUNTO:7001,http://$IP_B:7001 consorcio
```

`BLOCKCHAIN` é a lista de nós que a empresa usa: o dela primeiro, os outros se ele cair.
O atalho `subir` também apaga antes os contêineres antigos daquela empresa (os dados
continuam, porque ficam nos volumes).

## 3. Conferir que está tudo no ar

```bash
# atalho
bash demo.sh estado

# docker
curl -s http://$IP_VAIJUNTO:7001/estado; echo
curl -s http://$IP_B:7001/estado; echo
curl -s http://$IP_C:7001/estado; echo
```

Os três nós com a mesma altura e o mesmo último hash: a rede está de pé. Se um não
responder, é rede ou firewall (passo 1).

## 4. Os comandos da apresentação

### Log do nó ao vivo (cada `bloco N fechado`; Ctrl+C sai)

```bash
bash demo.sh log empresab
docker logs -f no-empresab
```

### A pasta do nó e os blocos guardados nela

```bash
bash demo.sh blocos empresab          # a pasta e um resumo de cada bloco
bash demo.sh blocos empresab 5        # o bloco 5 inteiro, como está no arquivo

docker exec no-empresab python -m blockchain.ver_cadeia /dados
docker exec no-empresab python -m blockchain.ver_cadeia /dados 5
```

O resumo mostra, para cada bloco: hash, hash do anterior, quem propôs, quais empresas
assinaram e as transações.

### Clientes

```bash
bash demo.sh passageiro vaijunto
bash demo.sh motorista empresab

docker run -it --rm -e EMPRESA_URL=http://$IP_VAIJUNTO:5001 consorcio python -m clientes.passageiro
docker run -it --rm -e EMPRESA_URL=http://$IP_B:5001 consorcio python -m clientes.motorista
```

No primeiro acesso a uma empresa, o cliente pede o documento (CPF). O mesmo usuário e
senha dão a mesma carteira em qualquer empresa.

### Datas para publicar as caronas

```bash
bash demo.sh datas

date -d '+1 hour' '+%d/%m/%Y %H:%M'    # HOJE
date -d '+2 days' '+%d/%m/%Y'          # DAQUI A 2 DIAS (mais de 24 h: cancelamento sem multa)
```

A partida precisa estar no futuro para alguém reservar. O motorista pode concluir a
viagem a qualquer momento depois da reserva.

### Derrubar e religar um nó

```bash
bash demo.sh derrubar empresac
bash demo.sh religar empresac

docker kill no-empresac
docker start no-empresac
```

Com o nó fora, a rede segue com os outros dois. Ao voltar, ele busca os blocos que
perdeu (passo 3 para conferir). Para derrubar uma empresa em vez do nó:
`docker kill empresab` e `docker start empresab`.

### Adulterar um nó

Com o nó **rodando**:

```bash
bash demo.sh adulterar empresab rodando

docker exec no-empresab python -m blockchain.adulterar /dados
sleep 5; docker logs no-empresab 2>&1 | grep -E "adulterado|restaurado"
```

Com o nó **parado** (a adulteração é feita direto no volume de dados dele):

```bash
bash demo.sh adulterar empresab parado

docker stop no-empresab
docker run --rm -v no_empresab:/dados consorcio python -m blockchain.adulterar /dados
docker start no-empresab
sleep 5; docker logs no-empresab 2>&1 | grep -E "adulterado|restaurado"
```

O script aumenta uma emissão de créditos num bloco antigo e recalcula os hashes.
Rodando, o nó percebe em poucos segundos e restaura o arquivo (`restaurado`). Parado,
ao subir ele descarta os blocos falsos (`historico local adulterado`) e busca os
verdadeiros nos outros nós. Nos dois casos, ninguém mexe em nada. No fim, o passo 3
mostra os 3 nós iguais.

### Auditoria

```bash
bash demo.sh auditoria cadeia
bash demo.sh auditoria usuario ENDERECO
bash demo.sh auditoria reserva CODIGO

docker run --rm -v "$(pwd)/rede:/app/rede" -e BLOCKCHAIN=$NOS_TODOS consorcio python -m blockchain.auditoria cadeia
docker run --rm -v "$(pwd)/rede:/app/rede" -e BLOCKCHAIN=$NOS_TODOS consorcio python -m blockchain.auditoria usuario ENDERECO
docker run --rm -v "$(pwd)/rede:/app/rede" -e BLOCKCHAIN=$NOS_TODOS consorcio python -m blockchain.auditoria reserva CODIGO
```

O `ENDERECO` de alguém aparece em "carteira" no cliente; o `CODIGO` de uma reserva, em
"minhas reservas". O auditor baixa a cadeia inteira e confere tudo sozinho, sem
nenhuma empresa; só precisa do `genesis.json`, que é público.

### Testes

```bash
bash demo.sh testes

docker run --rm consorcio python -m testes.testes_blockchain
docker run --rm consorcio python -m testes.testes_reservas
```

Não precisam da rede no ar: sobem sozinhos 3 nós e 3 empresas dentro do contêiner. O
primeiro leva menos de 1 minuto e o segundo uns 3. Para rodar só alguns, passe parte
do nome: `docker run --rm consorcio python -m testes.testes_blockchain adulterado`.

### Simulador de carga

```bash
docker run --rm consorcio python -m testes.simulador --empresas http://$IP_VAIJUNTO:5001,http://$IP_B:5001,http://$IP_C:5001 --semear 5000 --passageiros 30 --duracao 60
```

### Recomeçar do zero

```bash
bash demo.sh limpar empresab

docker rm -f no-empresab empresab
docker volume rm no_empresab empresab_dados
```

Em cada PC, com a empresa dele. Depois, passo 2 de novo. A `rede/` continua.

## 5. Roteiro da apresentação

Antes de começar: os 3 PCs no ar (passo 2), o log do nó aberto no PC 2 e os 4
clientes abertos:

| Quem | PC | Comando |
|---|---|---|
| bruno (motorista) | PC 2 | `bash demo.sh motorista empresab` |
| carla (motorista) | PC 3 | `bash demo.sh motorista empresac` |
| ana (passageira) | PC 1 | `bash demo.sh passageiro vaijunto` |
| bia (passageira) | PC 3 | `bash demo.sh passageiro empresac` |

Cada pessoa usa um CPF diferente. As datas saem de `bash demo.sh datas`: **HOJE** e
**DAQUI A 2 DIAS**. Cidades sempre iguais: `Feira de Santana`, `Salvador`, `Camacari`.

| # | Onde | O quê | Resultado esperado | Item |
|---|---|---|---|---|
| 1 | qualquer PC | `bash demo.sh auditoria cadeia` | os 3 nós `igual` | 1, 2 |
| 2 | bruno, carla | bruno publica `Feira de Santana, Salvador` HOJE, preço 30, e a mesma rota DAQUI A 2 DIAS, preço 30. carla publica `Salvador, Camacari` HOJE, preço 25 | carteira dos dois: R$ 0 | — |
| 3 | ana | recarregar R$ 100; buscar `Feira de Santana` → `Camacari` HOJE; reservar o itinerário das duas empresas | R$ 55, 2 trechos, com a reputação dos motoristas; "minhas reservas": `TRAVADA`; carteira: R$ 45; no log: `bloco N fechado` | 4, 5, 7, 8 |
| 4 | ana | reservar de novo o mesmo itinerário | `pagamento recusado: saldo insuficiente` | 4 |
| 5 | ana | reservar `Feira de Santana` → `Salvador` DAQUI A 2 DIAS e cancelar essa reserva | `falta mais de 24 h para a partida: o valor volta inteiro`; saldo vai a R$ 15 e volta a R$ 45 | 6 |
| 6 | bia | recarregar R$ 100, reservar `Feira de Santana` → `Salvador` HOJE e cancelar | `falta menos de 24 h`; saldo R$ 85 e 1 cancelamento tardio na reputação | 6, 7 |
| 7 | bruno, ana, carla | bruno: "concluir viagem" na carona de HOJE (embarcou: s); ana tenta cancelar; carla: "concluir viagem" | bruno R$ 15 (a multa da bia) e a reserva da ana ainda `TRAVADA`; cancelar: `um motorista ja concluiu essa viagem`; depois da carla: ana `PAGA`, bruno R$ 45, carla R$ 25 | 5 |
| 8 | ana | "avaliar motorista" (bruno, nota 5) e avaliar de novo | o segundo: `voce ja avaliou essa pessoa nessa viagem` | 7, 8 |
| 9 | PC 2 | `bash demo.sh passageiro empresab`, entrar como ana (mesma senha e CPF) | mesmo endereço e saldo R$ 45 | 7 |
| 10 | PC 3 | `bash demo.sh derrubar empresac`; bia reserva `Feira de Santana` → `Salvador` HOJE; `bash demo.sh religar empresac` | a reserva é confirmada com 2 nós; o nó volta com o mesmo bloco dos outros | 2 |
| 11 | qualquer PC | `bash demo.sh blocos empresab` | o bloco feito com a empresac fora aparece `assinado por: empresab, vaijunto` | 2, 3 |
| 12 | PC 2 | `bash demo.sh adulterar empresab rodando` e `bash demo.sh adulterar empresab parado` | `restaurado` e `historico local adulterado no bloco N`; os 3 nós iguais no fim | 3 |
| 13 | qualquer PC | `bash demo.sh auditoria reserva CODIGO_DA_ANA` e `bash demo.sh auditoria usuario ENDERECO_DO_BRUNO` | o itinerário e quem assinou cada passo; o histórico do saldo do bruno, bloco a bloco | 9 |
| 14 | — | `bash demo.sh testes`, rodado antes da apresentação | 18 testes passando | 10 |

Se o tutor pedir para derrubar ou adulterar outro nó, é o mesmo comando com o nome da
outra empresa, rodado no PC dela (é lá que está o contêiner).

## 6. Se algo der errado

| Sintoma | Solução |
|---|---|
| `permission denied` no Docker | `sudo` na frente (`sudo bash demo.sh ...` ou `sudo docker ...`) |
| a imagem não monta (sem internet) | monte num PC com internet, `docker save consorcio -o consorcio.tar`, leve no pendrive e rode `docker load -i consorcio.tar` |
| a pasta `rede/` aparece vazia dentro do contêiner | o Docker do snap só enxerga a pasta pessoal: rode o projeto de `~/consorcio` (passo 1) |
| `No such file or directory: 'rede/genesis.json'` | copie a mesma `rede/` para os 3 PCs (não crie uma em cada) |
| `Permission denied` ao copiar a `rede/` | `sudo chown -R $USER rede` |
| um nó não responde no passo 3 | `sudo ufw allow 5001/tcp && sudo ufw allow 7001/tcp`; confira o IP no `ips.sh` com `hostname -I` (não use o `172.17.x.x`, que é do Docker) |
| `Conflict. The container name ... is already in use` | `docker rm -f no-<empresa> <empresa>` (o atalho `subir` já faz isso) |
| um nó parado num bloco, log com `horario no futuro` | relógio do PC errado: `sudo timedatectl set-ntp true` |
| `source ips.sh` dá IP com `^M` | o `ips.sh` foi salvo no Windows: `sed -i 's/\r$//' ips.sh` |
| `$'\r': command not found` ao rodar o `demo.sh` | o arquivo foi salvo no Windows: `sed -i 's/\r$//' demo.sh` |
| a busca não acha o itinerário | cidade escrita diferente, ou data errada |
| `a viagem ja partiu` | a carona já passou do horário: publique outra com a data de `bash demo.sh datas` |

Se aparecer outro erro: `docker logs no-<empresa>` e `docker logs <empresa>`.

## 7. Um PC só (Windows ou Linux)

Para ensaiar em casa ou testar num computador só. Aqui o `demo.sh` **não serve**: ele
é para o laboratório, com Linux e 3 PCs (num PC só, os 3 nós disputariam a mesma porta
7001). Num PC só, o `docker compose` sobe os 6 contêineres de uma vez, e os comandos
abaixo funcionam igual no PowerShell do Windows e no terminal do Linux, tirando os
poucos casos da tabela no fim.

### Preparar e subir

Na pasta do projeto:

```bash
docker build -t consorcio .
docker compose up --build -d
docker compose ps                  # 6 contêineres rodando
```

Se a pasta `rede/` ainda não existe, crie antes do `docker compose up`:

```bash
docker run --rm -v "${PWD}/rede:/app/rede" consorcio python -m blockchain.gerar_rede vaijunto empresab empresac
```

(no Linux, `$(pwd)` no lugar de `${PWD}`)

Nesse modo, cada empresa tem a sua porta:

| Empresa | Nó | Servidor |
|---|---|---|
| vaijunto | 7001 | 5001 |
| empresab | 7002 | 5002 |
| empresac | 7003 | 5003 |

### Conferir

Abra no navegador `http://localhost:7001/estado`, `http://localhost:7002/estado` e
`http://localhost:7003/estado`, ou no terminal:

```bash
curl http://localhost:7001/estado
curl http://localhost:7002/estado
curl http://localhost:7003/estado
```

Os três com a mesma `altura` e o mesmo `ultimo_hash`. Outra forma, sem `curl` nem
navegador, é a auditoria (mais abaixo): ela compara os 3 nós e mostra `igual` para
cada um.

### Os comandos da apresentação

Cada um tem o equivalente no laboratório indicado ao lado.

Log do nó ao vivo (`bash demo.sh log empresab`):

```bash
docker compose logs -f no-empresab
```

A pasta do nó e os blocos (`bash demo.sh blocos empresab`):

```bash
docker compose exec no-empresab python -m blockchain.ver_cadeia /dados
docker compose exec no-empresab python -m blockchain.ver_cadeia /dados 5
```

Clientes (`bash demo.sh passageiro vaijunto`, `bash demo.sh motorista empresab`):

```bash
docker compose run --rm -e EMPRESA_URL=http://vaijunto:5001 vaijunto python -m clientes.passageiro
docker compose run --rm -e EMPRESA_URL=http://empresab:5001 empresab python -m clientes.motorista
```

Para outra empresa, troque o nome nos dois lugares (`empresac:5001 empresac`).

Derrubar e religar um nó (`bash demo.sh derrubar empresac`, `religar empresac`):

```bash
docker compose kill no-empresac
docker compose start no-empresac
```

Adulterar com o nó rodando (`bash demo.sh adulterar empresab rodando`):

```bash
docker compose exec no-empresab python -m blockchain.adulterar /dados
docker compose logs no-empresab | grep -E "adulterado|restaurado"
```

Adulterar com o nó parado (`bash demo.sh adulterar empresab parado`):

```bash
docker compose stop no-empresab
docker compose run --rm no-empresab python -m blockchain.adulterar /dados
docker compose start no-empresab
docker compose logs no-empresab | grep -E "adulterado|restaurado"
```

Auditoria (`bash demo.sh auditoria cadeia`):

```bash
docker compose run --rm -e BLOCKCHAIN=http://no-vaijunto:7001,http://no-empresab:7001,http://no-empresac:7001 no-vaijunto python -m blockchain.auditoria cadeia
```

Para os outros dois, troque o `cadeia` do final por `usuario ENDERECO` ou
`reserva CODIGO`.

Testes (`bash demo.sh testes`):

```bash
docker run --rm consorcio python -m testes.testes_blockchain
docker run --rm consorcio python -m testes.testes_reservas
```

Desligar tudo:

```bash
docker compose down              # para e apaga os contêineres; os blocos continuam
docker compose down -v           # apaga também os dados: a blockchain recomeça do zero
```

### O que muda no Windows (PowerShell)

| Para | Linux | Windows (PowerShell) |
|---|---|---|
| a pasta atual num `-v` | `"$(pwd)/rede:/app/rede"` | `"${PWD}/rede:/app/rede"` |
| consultar um nó | `curl http://localhost:7001/estado` | `Invoke-RestMethod http://localhost:7001/estado`, ou o endereço no navegador |
| filtrar o log | `\| grep -E "adulterado\|restaurado"` | `\| Select-String "adulterado\|restaurado"` |
| data de HOJE | `date -d '+1 hour' '+%d/%m/%Y %H:%M'` | `(Get-Date).AddHours(1).ToString("dd/MM/yyyy HH:mm")` |
| data DAQUI A 2 DIAS | `date -d '+2 days' '+%d/%m/%Y'` | `(Get-Date).AddDays(2).ToString("dd/MM/yyyy")` |
