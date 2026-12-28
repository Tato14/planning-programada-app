# Activitat programada de Telediagnòstic

Proposa, setmana a setmana, **quin radiòleg informa cada agenda** a partir de les cobertures dels centres i del quadre de Gestió TD. Gestió TD revisa la proposta, la valida, i l'eina prepara un correu per radiòleg i el calendari de cada centre.

L'eina no envia res ni decideix sola: proposa, comprova i explica.

## El circuit

1. **Cobertures.** Cada centre envia la seva (plantilla comuna o tal com la fa ara). RM3 arriba com a extracció del SAP.
2. **Proposta.** Primer l'activitat fixa de cadascú i després l'extra, segons el quadre de Gestió TD.
3. **Revisió.** A la pantalla o a l'Excel: conforme, canviar, compartir, rebutjar o treure. L'eina torna a comprovar les regles.
4. **Correus.** Un esborrany per radiòleg, amb l'activitat fixa i l'extra separades.
5. **Setmana següent.** Es parteix de l'assignació validada: rotació de les agendes, equitat de l'extra i pendents que s'arrosseguen.

## Com es fa servir

**App**

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

"Carregar la demo" ensenya tot el circuit amb dades fictícies.

**Línia d'ordres**

```bash
python -m programada proposa --quadre Quadre_TD.xlsx --cobertures cobertures/*.xlsx --setmanes 2027-01-11 -o Proposta.xlsx
python -m programada valida  --quadre Quadre_TD.xlsx --proposta Proposta.xlsx -o Assignacio.xlsx --correus Correus.zip
python -m programada proposa --quadre Quadre_TD.xlsx --cobertures cobertures/*.xlsx --setmanes 2027-01-18 --anterior Assignacio.xlsx
python -m programada plantilles -o plantilles
python -m programada demo -o demo
```

`--setmanes` accepta dates (qualsevol dia de la setmana) o un mes (`2027-01`: les setmanes que comencen en un dilluns d'aquell mes).

## Què llegeix

**Quadre de Gestió TD** (`plantilles/Plantilla_Quadre_TD.xlsx`). També accepta el fitxer que ja manté Gestió TD, amb les pestanyes «Actividad fija IA», «Actividad extra IA» i «Centros y premisas».

| Pestanya | Contingut |
|---|---|
| Activitat fixa | Estudis fixos setmanals (o un rang) i centres per ordre |
| Activitat extra | Mitjana i màxim setmanals, si cal per modalitat, i centres per ordre de prioritat |
| Centres | Per on entren les peticions, si s'assigna per agendes o per exploracions, protocol·lització prèvia, rotació, qui hi fa activitat fixa i qui extra |
| Regles | Les excepcions: `Exclusiu`, `Ordre` (opció 1, 2, 3), `Fix`, `Primer`, `Compta` |
| Absències | Períodes; redueixen la capacitat de la setmana en proporció |
| Paràmetres | Marge, lot mínim, pes de la complexitat, dades dels correus |

**Cobertures** (`plantilles/Plantilla_Cobertura.xlsx`, amb desplegables i exemples). Llegeix igualment les que arriben amb columnes canviades, títols a sobre, abreviatures (NRL, MSQ, SME, TAC), setmanes escrites a mà, anys mal posats, files repetides o només el total del mes. Tot el que interpreta o no entén surt als avisos amb el fitxer i la fila.

**Extraccions del SAP** (una fila per estudi). Només se'n llegeixen data, sala i prestació. La columna de pacient no es llegeix mai.

## Què dona

Un Excel amb Resum, **Proposta** (editable, amb desplegables), Per radiòleg (fixa i extra de cada setmana contra el seu quadre), **un calendari per centre** amb el format del planning de TD (setmana, màquina i franja), els volums de la plataforma, el RIS i RM3, Pendents (amb el motiu), Avisos, Paràmetres i regles, i l'Històric que dona continuïtat.

Un cop validada, l'Excel diu quins canvis hi ha fet Gestió TD i què havia proposat l'eina.

Un zip amb els esborranys de correu (`.eml`, s'obren amb l'Outlook), que diuen on s'informa cada cosa (SAP del centre, RIS o plataforma), i una taula `tCorreus` per enviar-los amb Power Automate.

## Com decideix

El detall és a [`docs/Regles_assignacio.md`](docs/Regles_assignacio.md). En resum: cobrir tota la demanda; omplir els estudis fixos de cadascú, primer als seus centres; seguir les opcions 1, 2 i 3 on n'hi ha; repartir l'extra en proporció a la mitjana declarada, comptant les últimes quatre setmanes; respectar el centre prioritari; no partir agendes, i rotar-les on toca. Les mateixes dades donen sempre la mateixa proposta.

## Codi

| Mòdul | Què fa |
|---|---|
| `config_io`, `coverage_io` | Lectura del quadre i de les cobertures |
| `normalize`, `names`, `xlsx_tables` | Textos, dates, òrgans, noms de radiòlegs i centres, taules |
| `engine` | Qui pot fer cada agenda i el càlcul setmanal (OR-Tools CP-SAT) |
| `memory` | El que es recorda d'una setmana a l'altra |
| `validator` | Torna a comprovar totes les regles sense fer servir el motor |
| `proposal` | Decisions de Gestió TD, relectura de l'Excel i continuïtat |
| `writer`, `emails`, `templates` | Excel, correus i plantilles |
| `demo` | Joc de dades fictici |
| `app/app.py`, `cli` | Interfície i línia d'ordres |

Tests: `python -m pytest -q`.

## Protecció de dades

**Regla dura: cap fitxer amb noms o correus reals no entra mai al repositori.** El `.gitignore` bloqueja tots els Excel excepte les plantilles buides i la demo (`demo/DEMO_*`), i un test ho comprova.

L'app no desa res al disc. Tot i així, el quadre i els correus són dades personals de professionals i les extraccions del SAP porten identificadors de pacient: amb dades reals, l'eina s'ha d'executar en un equip o servidor de l'IDI (vegeu [`HANDOFF.md`](HANDOFF.md)), no a Streamlit Cloud.

## Fora d'abast, de moment

Enviar els correus, recollir l'acceptació dels radiòlegs, escriure al SAP o al RIS, i el seguiment de la signatura i del temps de resposta.
