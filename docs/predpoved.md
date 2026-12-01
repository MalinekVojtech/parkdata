# Jak funguje předpověď obsazenosti

## Vzorec

    ô(t) = h(t) + (o_teď − h(teď)) · e^(−Δt / τ)

- **h(t)** – historický průměr obsazenosti pro stejný den v týdnu a stejný 15min úsek (čas Europe/Prague).
- **o_teď** – aktuální obsazenost (počítaná z událostí).
- **o_teď − h(teď)** – o kolik je teď víc/méně aut než obvykle.
- **e^(−Δt/τ)** – tahle odchylka s delším výhledem slábne a předpověď se vrací k historii.

## Proč τ = 30 minut

Výjimečná situace (akce, výpadek) se na parkovišti obvykle projeví zhruba půl hodiny až hodinu.
S τ = 30 min zbývá z odchylky po 30 min 37 %, po 1 h 14 % a po 2 h jen 2 %.
Pro krátké výhledy (řidič přijede za 5–20 min) tedy věříme hlavně aktuálnímu stavu,
pro výhled přes 1,5 h hlavně historii.

## Příklad výpočtu

Palladium (kapacita 200), úterý 9:00. Řidič přijede v 9:30 (Δt = 30 min).

- o_teď = 150, h(9:00) = 120 → teď je o 30 aut víc než obvykle
- h(9:30) = 130
- ô = 130 + 30 · e^(−30/30) = 130 + 30 · 0,37 = **141 aut** → předpověď 59 volných míst

## Pravděpodobnost volného místa

Předpokládáme, že skutečná obsazenost je kolem ô s rozptylem jako v historii
(směrodatná odchylka σ téhož úseku). Čím blíž „teď“, tím menší nejistota:
σ_výsledné = σ · √(1 − e^(−2Δt/τ)).
Pravděpodobnost = P(obsazenost < kapacita) z normálního rozdělení.

## Když historie chybí

Má-li úsek méně než 3 záznamy, vrátíme jen aktuální stav a `lowConfidence: true`.
