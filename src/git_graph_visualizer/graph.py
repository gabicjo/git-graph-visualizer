"""Layout do grafo de commits em lanes verticais.

Algoritmo clássico de lanes (usado por visualizadores de Git):
mantém-se uma lista de "lanes", cada uma esperando um commit
específico (o próximo a aparecer nela). Para cada commit, na ordem
do `git log`:

* ele ocupa a lane que o aguardava (ou a primeira lane livre);
* o primeiro pai continua a própria lane para baixo;
* pais extras (merge) reutilizam a lane que já os aguarda ou abrem
  uma nova lane — gerando a curva de convergência/divergência;
* se o commit era aguardado por várias lanes (branch point), as
  outras lanes convergem para o ponto dele — curva de entrada.

O resultado (`GraphRow`) é tudo que o delegate de pintura precisa:
quais lanes estão ativas acima/abaixo da linha e quais curvas
entram/saem do ponto do commit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .models import CommitInfo

# Paleta das lanes, inspirada no grafo das imagens de referência:
# lima (principal), laranja, vermelho e roxo ciclando.
LANE_COLORS: tuple[str, ...] = (
    "#C6FF33",  # principal
    "#E8944A",  # laranja
    "#E25C5C",  # vermelho
    "#A06BE8",  # roxo
    "#4C8DFF",  # azul
    "#E5C04B",  # amarelo
)


def lane_color(lane: int) -> str:
    """Cor hexadecimal da lane (principal sempre lima #C6FF33)."""
    return LANE_COLORS[lane % len(LANE_COLORS)]


@dataclass(frozen=True, slots=True)
class GraphRow:
    """Geometria de uma linha do grafo.

    Attributes:
        hash: Hash do commit da linha.
        lane: Lane ocupada pelo ponto do commit.
        incoming_lanes: Lanes que convergem para este ponto vindas de
            cima (branch point aguardado por mais de uma lane).
        outgoing_lanes: Lanes para onde o ponto diverge para baixo
            (pais extras de um merge).
        active_before: Lanes ativas no topo da linha, por índice.
        active_after: Lanes ativas na base da linha, por índice.
        is_head: True se o commit é o HEAD (ponto vazado).
    """

    hash: str
    lane: int
    incoming_lanes: tuple[int, ...]
    outgoing_lanes: tuple[int, ...]
    active_before: tuple[bool, ...]
    active_after: tuple[bool, ...]
    is_head: bool = False

    @property
    def lane_count(self) -> int:
        """Maior número de lanes tocado por esta linha."""
        count = self.lane + 1
        count = max(count, len(self.active_before), len(self.active_after))
        for lane in (*self.incoming_lanes, *self.outgoing_lanes):
            count = max(count, lane + 1)
        return count


def layout_graph(commits: Sequence[CommitInfo]) -> tuple[GraphRow, ...]:
    """Calcula as lanes para commits já ordenados (topo-order)."""
    lanes: list[str | None] = []
    rows: list[GraphRow] = []

    for commit in commits:
        active_before = tuple(expected is not None for expected in lanes)

        matches = [
            index for index, expected in enumerate(lanes) if expected == commit.hash
        ]
        if matches:
            lane = matches[0]
            incoming = tuple(matches[1:])
            for other in incoming:
                lanes[other] = None
        else:
            incoming = ()
            lane = _first_free(lanes, excluded=set())
            if lane is None:
                lane = len(lanes)
                lanes.append(None)

        while len(lanes) <= lane:
            lanes.append(None)
        lanes[lane] = commit.hash

        outgoing: list[int] = []
        if commit.parents:
            lanes[lane] = commit.parents[0]
            for parent in commit.parents[1:]:
                target = _lane_awaiting(lanes, parent)
                if target is None:
                    target = _first_free(lanes, excluded={lane, *incoming})
                    if target is None:
                        lanes.append(parent)
                        target = len(lanes) - 1
                    else:
                        lanes[target] = parent
                if target != lane and target not in outgoing:
                    outgoing.append(target)
        else:
            lanes[lane] = None

        while lanes and lanes[-1] is None:
            lanes.pop()

        rows.append(
            GraphRow(
                hash=commit.hash,
                lane=lane,
                incoming_lanes=incoming,
                outgoing_lanes=tuple(outgoing),
                active_before=active_before,
                active_after=tuple(expected is not None for expected in lanes),
                is_head=commit.is_head,
            )
        )

    return tuple(rows)


def _first_free(lanes: list[str | None], *, excluded: set[int]) -> int | None:
    for index, expected in enumerate(lanes):
        if expected is None and index not in excluded:
            return index
    return None


def _lane_awaiting(lanes: list[str | None], commit_hash: str) -> int | None:
    for index, expected in enumerate(lanes):
        if expected == commit_hash:
            return index
    return None
