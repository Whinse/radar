# Radar Regulatório

Painel de estudo sobre legislação de alimentos: https://whinse.github.io/radar/

## O robô

Todo dia, por volta das 8h40 (horário de Brasília), o GitHub Actions roda `robo/radar.py`. Ele procura normas novas e grava o resultado em `dados/achados.json`, e o painel mostra a lista no quadro "Saiu no oficial".

**Onde procura**
- Anvisa: todos os atos publicados no Diário Oficial da União, pelo AnvisaLegis
- MAPA: consultas públicas
- MAPA: notícias que falam de regra (portaria, consulta, regulamento)

**O que ele não faz**
- Não interpreta a norma nem muda as fichas do painel. Só avisa que algo saiu, com o link oficial.
- Não lê as portarias do MAPA direto do Diário Oficial, porque o site do Diário não permite robôs. O caminho oficial é o INLABS, da Imprensa Nacional, que pede cadastro.

## Como mexer

- **Rodar à mão:** aba **Actions**, **Atualizar o Radar**, botão **Run workflow**.
- **Mudar uma palavra:** abra `robo/palavras.txt`, clique no lápis, escreva uma palavra por linha e salve em **Commit changes**. Vale na próxima execução.
- **Mudar o horário:** linha `cron` em `.github/workflows/radar.yml`. A hora ali é UTC, 3 horas à frente de Brasília.
- **Ver se deu certo:** em **Actions**, verde é certo e vermelho é erro. Fica vermelho se uma fonte falhar por 3 dias.

Uso pessoal e de estudo. Vale sempre o texto oficial.
