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

Cada lane carrega o nome da branch à qual seus commits pertencem:
definido pela ref na ponta da branch (ou no pai de um merge) e
propagado lane abaixo até o branch point. A branch principal
rotula suas lanes como ``None`` (sem etiqueta na UI).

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


def set_lane_colors(primary: str, secondary: Sequence[str]) -> None:
    """Define a paleta das lanes: cor principal + cores secundárias."""
    global LANE_COLORS
    # A paleta nunca fica vazia: lane_color usa módulo sobre o tamanho.
    fallback = LANE_COLORS[0] if LANE_COLORS else "#C6FF33"
    LANE_COLORS = (
        primary or fallback,
        *(color for color in secondary if color),
    )


def lane_color(lane: int) -> str:
    """Cor hexadecimal da lane (principal na cor principal do grafo)."""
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
        branch_label: Nome da branch dona do commit, ou ``None`` para
            commits da branch principal/desconhecidos.
        tags: Tags que apontam para o commit (metadados, não lanes).
    """

    hash: str
    lane: int
    incoming_lanes: tuple[int, ...]
    outgoing_lanes: tuple[int, ...]
    active_before: tuple[bool, ...]
    active_after: tuple[bool, ...]
    is_head: bool = False
    branch_label: str | None = None
    tags: tuple[str, ...] = ()

    @property
    def lane_count(self) -> int:
        """Maior número de lanes tocado por esta linha."""
        count = self.lane + 1
        count = max(count, len(self.active_before), len(self.active_after))
        for lane in (*self.incoming_lanes, *self.outgoing_lanes):
            count = max(count, lane + 1)
        return count


def layout_graph(
    commits: Sequence[CommitInfo],
    principal_branch: str | None = None,
) -> tuple[GraphRow, ...]:
    """Calcula as lanes para commits já ordenados (topo-order)."""
    principal = principal_branch or _infer_principal(commits)
    by_hash = {commit.hash: commit for commit in commits}
    lanes: list[str | None] = []
    lane_labels: list[str | None] = []
    rows: list[GraphRow] = []

    for commit in commits:
        active_before = tuple(expected is not None for expected in lanes)

        matches = [
            index for index, expected in enumerate(lanes) if expected == commit.hash
        ]
        converging_labels: list[str | None] = [
            lane_labels[index] if index < len(lane_labels) else None
            for index in matches
        ]
        if matches:
            lane = matches[0]
            incoming = tuple(matches[1:])
            for other in incoming:
                lanes[other] = None
                if other < len(lane_labels):
                    lane_labels[other] = None
        else:
            incoming = ()
            lane = _first_free(lanes, excluded=set())
            if lane is None:
                lane = len(lanes)
                lanes.append(None)
                lane_labels.append(None)

        while len(lanes) <= lane:
            lanes.append(None)
        while len(lane_labels) <= lane:
            lane_labels.append(None)
        lanes[lane] = commit.hash

        # Rótulo da branch: ref do próprio commit tem precedência;
        # senão, o rótulo que a lane já carregava. Num branch point
        # convergindo de uma lane principal (None), o commit é dela.
        if commit.branches:
            lane_label = _branch_label_for(commit, principal)
        elif matches:
            lane_label = converging_labels[0]
            if incoming and any(label is None for label in converging_labels):
                lane_label = None
        else:
            lane_label = None
        lane_labels[lane] = lane_label

        outgoing: list[int] = []
        if commit.parents:
            # Pai fora do conjunto (corte de limite ou filtro ativo) não
            # abre lane: a lane termina aqui, sem linha órfã para baixo.
            first_parent = commit.parents[0]
            if first_parent in by_hash:
                lanes[lane] = first_parent
            else:
                lanes[lane] = None
                lane_labels[lane] = None
            for parent in commit.parents[1:]:
                if parent not in by_hash:
                    continue
                target = _lane_awaiting(lanes, parent)
                if target is None:
                    # Lane nova para o pai extra: rótulo vem da ref dele.
                    parent_commit = by_hash.get(parent)
                    parent_label = (
                        _branch_label_for(parent_commit, principal)
                        if parent_commit is not None
                        else None
                    )
                    target = _first_free(lanes, excluded={lane, *incoming})
                    if target is None:
                        lanes.append(parent)
                        lane_labels.append(parent_label)
                        target = len(lanes) - 1
                    else:
                        lanes[target] = parent
                        while len(lane_labels) <= target:
                            lane_labels.append(None)
                        lane_labels[target] = parent_label
                if target != lane and target not in outgoing:
                    outgoing.append(target)
        else:
            lanes[lane] = None
            lane_labels[lane] = None

        while lanes and lanes[-1] is None:
            lanes.pop()
            if lane_labels:
                lane_labels.pop()

        rows.append(
            GraphRow(
                hash=commit.hash,
                lane=lane,
                incoming_lanes=incoming,
                outgoing_lanes=tuple(outgoing),
                active_before=active_before,
                active_after=tuple(expected is not None for expected in lanes),
                is_head=commit.is_head,
                branch_label=lane_label,
                tags=commit.tags,
            )
        )

    return tuple(rows)


def _infer_principal(commits: Sequence[CommitInfo]) -> str | None:
    """Infere a branch principal pelas refs presentes nos commits."""
    all_branches = {branch for commit in commits for branch in commit.branches}
    for candidate in ("main", "master", "trunk"):
        if candidate in all_branches:
            return candidate
    return None


def _branch_label_for(commit: CommitInfo, principal: str | None) -> str | None:
    """Nome exibível da branch de um commit (``None`` se for a principal)."""
    if principal is not None and principal in commit.branches:
        return None
    for branch in commit.branches:
        if branch != principal:
            return branch
    return None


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
