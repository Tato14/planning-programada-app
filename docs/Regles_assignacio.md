# Com decideix l'eina

Una setmana va de dilluns a diumenge. El mes són les setmanes que comencen en un dilluns d'aquell mes (novembre de 2026: del 2/11 al 6/12). Cada setmana es calcula en ordre i recorda les anteriors.

## Què s'assigna

| Centre | Unitat | Es pot partir? |
|---|---|---|
| SAP | L'agenda sencera | No. Només si Gestió TD la comparteix |
| Plataforma, RIS, RM3 | Exploracions de la setmana, per modalitat i òrgan | Sí, en lots de 5 com a mínim (paràmetre) |

La càrrega d'una agenda són les seves exploracions multiplicades pel pes de la complexitat (1 per defecte). Una regla `Compta` li pot donar un valor fix per a un radiòleg.

## Qui pot fer una agenda

Es descarta, i es diu per què, qui:

- no fa aquella modalitat o algun dels òrgans de l'agenda (columna: neuro o múscul; pròstata: body)
- no hi és en tota la setmana
- no té capacitat declarada o consta com a inactiu
- no és a la roda d'un centre d'accés restringit (RIS)
- queda fora d'una regla `Exclusiu` o `Ordre`

Una regla o un pacte que diu un nom passa per davant del perfil, i s'avisa. Si a la roda del centre hi ha menys de quatre candidats, se'n proposen de fora, marcats (paràmetre).

## Capacitat

- **Fixa:** els estudis fixos setmanals del quadre. Qui no fa extra pot passar-ne fins al marge (20%) per no partir una agenda.
- **Extra:** mitjana i màxim setmanals. Mai més del màxim més el marge, tret d'una agenda sola. En dues setmanes seguides, mai més de dos màxims.
- **Absències:** redueixen la capacitat en proporció als dies laborables que falten.
- **Pactes** (radiòleg escrit a la cobertura, regla `Fix` o assignació ja validada): es respecten encara que passin del quadre. S'avisa, i aquella setmana no se li afegeix res més.

Què compta com a fixa: tot el que fa el radiòleg, fins als seus estudis fixos. Primer s'omplen amb els seus centres i, si no n'hi ha prou, amb l'activitat d'altres centres on ja col·labora, perquè la fixa és obligatòria. La resta és extra. Amb el paràmetre «Completar els fixos amb altres centres» a No, el que fa fora dels seus centres sempre és extra. Qui no és al quadre i surt per una regla `Exclusiu` no té fixos: tot és extra, i la seva capacitat no es comprova.

## Ordre de prioritats

1. Cobrir tota la demanda.
2. Omplir els estudis fixos de cadascú als seus centres. Si no n'hi ha prou per a tots, el dèficit es reparteix en proporció.
3. A les regles `Ordre`, l'opció 1 abans que la 2 i la 3.
4. Els radiòlegs amb la regla `Primer`, fins a la quantitat de la regla o la seva mitjana.
5. Completar els fixos que falten amb l'activitat d'altres centres on el radiòleg ja col·labora.
6. L'extra, en proporció a la mitjana de cadascú i comptant les quatre setmanes anteriors. De la mitjana al màxim, només si cal.
7. El centre prioritari de cada radiòleg, i pocs centres per persona. En la fixa el centre propi pesa més, perquè sigui estable.
8. On hi ha rotació, no repetir la mateixa agenda més setmanes de les pactades.
9. Els empats es resolen amb un sorteig fix: les mateixes dades donen sempre la mateixa proposta.

## Regles

| Tipus | Efecte | Exemple |
|---|---|---|
| `Exclusiu` | Només aquests radiòlegs. En una agenda mixta (Body/Cardio), la part exclusiva és seva i la resta es reparteix | RM cardio |
| `Ordre` | Opció 1, 2, 3 | RM de la plataforma |
| `Fix` | Sempre aquest radiòleg. Si no hi és, es busca substitut i s'avisa | Agendes de neuro d'un centre |
| `Primer` | Rep l'extra abans que els altres, fins al nombre d'estudis de Valor (en blanc, la seva mitjana) | Qui en fa cada setmana |
| `Compta` | L'agenda val N estudis per a aquell radiòleg | Agendes que compten com a 12 |

Cada regla es pot limitar per centre, modalitat, òrgan, sala, franja i dia. Si es contradiuen: el que diu la cobertura, després `Exclusiu`, després `Fix`.

## Revisió de Gestió TD

| Columna | Efecte |
|---|---|
| Decisió: en blanc o `Conforme` | Es valida |
| Decisió: `Rebutja` | Queda pendent, passa a la setmana següent i no es torna a proposar a la mateixa persona |
| Decisió: `Treu` | No la fa TD. No s'arrossega |
| Radiòleg final | Canvia el proposat o dona una pendent a algú |
| Comparteix amb, Estudis de l'altre | Reparteix l'agenda entre dos (en blanc, a mitges) |

Els canvis es respecten encara que se saltin una regla, però surten com a avís.

La proposta validada guarda a la columna «L'eina proposava» qui havia triat l'eina, i el Resum diu quantes agendes o volums ha canviat Gestió TD. És la mesura de si les regles escrites són prou bones.

## De setmana en setmana

L'assignació validada es torna a carregar i dona: qui ha fet cada agenda, l'extra que porta cadascú, les pendents (entren a la primera setmana nova) i, si es recalcula la mateixa setmana perquè entren més estudis, el que ja està validat, que no es toca.
