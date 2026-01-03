# orchestrator/core/workflow_graph.py
from typing import List, Dict, Any, Tuple
from collections import defaultdict, deque


class DAGValidationError(Exception):
    pass


def build_and_validate_dag(steps: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[int, List[int]]]:
    """
    Input 'steps' is a list of dicts with optional 'id' and 'depends_on' (list of ids)
    Returns:
      - normalized steps (ensures ids)
      - adjacency list mapping parent_id -> [child_ids]
    Raises DAGValidationError if cycle detected or invalid references.
    """
    # assign numeric ids if none provided
    normalized = []
    id_map = {}
    next_id = 1
    for s in steps:
        if "id" in s and s["id"] is not None:
            sid = s["id"]
        else:
            sid = next_id
            next_id += 1
        id_map[sid] = s
        ns = dict(s)
        ns["id"] = sid
        # normalize depends_on to list
        deps = ns.get("depends_on")
        if deps is None:
            ns["depends_on"] = []
        elif isinstance(deps, int):
            ns["depends_on"] = [deps]
        elif isinstance(deps, list):
            ns["depends_on"] = deps.copy()
        else:
            raise DAGValidationError("depends_on must be int or list of ints")
        normalized.append(ns)

    # validate references
    ids = set([s["id"] for s in normalized])
    for s in normalized:
        for p in s["depends_on"]:
            if p not in ids:
                raise DAGValidationError(f"Step {s['id']} depends on unknown step {p}")

    # build adjacency
    adj = defaultdict(list)
    indeg = {s["id"]: 0 for s in normalized}
    for s in normalized:
        for p in s["depends_on"]:
            adj[p].append(s["id"])
            indeg[s["id"]] += 1

    # detect cycles via Kahn's algorithm
    q = deque([nid for nid, d in indeg.items() if d == 0])
    seen = 0
    while q:
        v = q.popleft()
        seen += 1
        for c in adj.get(v, []):
            indeg[c] -= 1
            if indeg[c] == 0:
                q.append(c)

    if seen != len(normalized):
        raise DAGValidationError("Cycle detected in workflow steps")

    return normalized, dict(adj)
