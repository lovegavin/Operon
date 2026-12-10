"""Undirected biological network utilities (centrality, topology, communities)."""
from __future__ import annotations

import heapq
import math
from collections import deque

import numpy as np

from src.core.errors import StepError


def read_edges(form, edge_dim, field_dim, node_a_field="node_a", node_b_field="node_b",
               weight_field="", operator="network"):
    dims = list(form.dims)
    if len(dims) != 2:
        raise StepError(f"{operator}: expected a two-dimensional edge table")
    fields = form.labels[field_dim]
    if node_a_field not in fields or node_b_field not in fields:
        raise StepError(f"{operator}: missing node columns '{node_a_field}' / '{node_b_field}'")
    data = np.asarray(form.data)
    if data.ndim != 2:
        raise StepError(f"{operator}: edge table must be two-dimensional")

    names = list(form.labels[edge_dim])
    weight_col = -1
    if weight_field:
        if weight_field not in fields:
            raise StepError(f"{operator}: missing weight column '{weight_field}'")
        weight_col = fields[weight_field]
    a_col = fields[node_a_field]
    b_col = fields[node_b_field]
    encoders = (form.info or {}).get("encoders", {}).get(field_dim, {}) or {}

    def decode(field_name, row_index):
        code = int(round(float(data[row_index, fields[field_name]])))
        encoder = encoders.get(field_name) if isinstance(encoders, dict) else None
        inverse = getattr(encoder, "inverse", None) if encoder is not None else None
        if inverse:
            return str(inverse.get(code, code))
        return str(code)

    edges = []
    nodes = set()
    n_rows = int(data.shape[0])
    n_self_loops = 0
    n_nonpositive = 0
    for index in range(n_rows):
        a_name = decode(node_a_field, index)
        b_name = decode(node_b_field, index)
        if a_name == b_name:
            n_self_loops += 1
            continue
        weight = 1.0
        if weight_col >= 0:
            try:
                weight = float(data[index, weight_col])
            except (TypeError, ValueError) as exc:
                raise StepError(f"{operator}: edge row {index} has an invalid weight") from exc
            if not math.isfinite(weight) or weight <= 0:
                # A zero, negative or non-finite weight cannot act as a connection
                # strength or as a network distance.  Such edges are dropped and
                # counted; silently replacing them with 1.0 would fabricate an
                # unweighted edge that the input never declared.
                n_nonpositive += 1
                continue
        edges.append((a_name, b_name, weight))
        nodes.add(a_name)
        nodes.add(b_name)
    if not nodes:
        raise StepError(f"{operator}: no edges remained after filtering")
    stats = {
        "n_rows": n_rows,
        "n_kept": len(edges),
        "n_self_loops": n_self_loops,
        "n_nonpositive": n_nonpositive,
        "weighted": bool(weight_field),
    }
    return sorted(nodes), edges, stats


def adjacency(nodes, edges):
    graph = {name: {} for name in nodes}
    for a_name, b_name, weight in edges:
        graph[a_name][b_name] = graph[a_name].get(b_name, 0.0) + weight
        graph[b_name][a_name] = graph[b_name].get(a_name, 0.0) + weight
    return graph


def degrees(graph):
    return {name: float(len(neighbours)) for name, neighbours in graph.items()}


def component_sizes(graph):
    seen = set()
    sizes = []
    for start in sorted(graph):
        if start in seen:
            continue
        queue = deque([start])
        seen.add(start)
        size = 0
        while queue:
            current = queue.popleft()
            size += 1
            for neighbour in graph[current]:
                if neighbour not in seen:
                    seen.add(neighbour)
                    queue.append(neighbour)
        sizes.append(size)
    return sorted(sizes, reverse=True)


def bfs_distances(graph, start):
    distances = {start: 0}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        for neighbour in graph[current]:
            if neighbour not in distances:
                distances[neighbour] = distances[current] + 1
                queue.append(neighbour)
    return distances


def shortest_paths(graph, start):
    """Yield (node, distance, number_of_shortest_paths) via Brandes BFS."""
    distances = {start: 0}
    counts = {start: 1.0}
    queue = deque([start])
    order = []
    while queue:
        current = queue.popleft()
        order.append(current)
        for neighbour in graph[current]:
            if neighbour not in distances:
                distances[neighbour] = distances[current] + 1
                queue.append(neighbour)
            if distances[neighbour] == distances[current] + 1:
                counts[neighbour] = counts.get(neighbour, 0.0) + counts[current]
    return order, distances, counts


def betweenness(graph):
    score = {name: 0.0 for name in graph}
    for source in graph:
        order, distances, counts = shortest_paths(graph, source)
        dependency = {name: 0.0 for name in graph}
        for node in reversed(order):
            if node == source:
                continue
            for neighbour in graph[node]:
                if distances.get(neighbour) == distances[node] - 1:
                    dependency[neighbour] += counts[neighbour] / counts[node] * (1.0 + dependency[node])
            score[node] += dependency[node]
    n = len(graph)
    for name in score:
        if n > 2:
            score[name] *= 1.0 / ((n - 1) * (n - 2))
    return score


def closeness(graph):
    n = len(graph)
    score = {}
    for name in graph:
        distances = bfs_distances(graph, name)
        reachable = len(distances) - 1
        total = sum(distances.values())
        if total <= 0:
            score[name] = 0.0
        else:
            score[name] = (reachable / total) * (reachable / (n - 1)) if n > 1 else 0.0
    return score


def eigenvector(graph, iterations=500, tolerance=1e-12):
    names = list(graph)
    index = {name: position for position, name in enumerate(names)}
    n = len(names)
    vector = np.full(n, 1.0 / math.sqrt(n))
    for _ in range(iterations):
        updated = np.zeros(n)
        for name, neighbours in graph.items():
            for neighbour in neighbours:
                updated[index[name]] += vector[index[neighbour]]
        norm = float(np.linalg.norm(updated))
        if norm == 0.0:
            return {name: 0.0 for name in names}
        updated /= norm
        if float(np.abs(updated - vector).sum()) < tolerance:
            vector = updated
            break
        vector = updated
    return {name: float(vector[index[name]]) for name in names}


def pagerank(graph, damping=0.85, iterations=500, tolerance=1e-12):
    names = list(graph)
    n = len(names)
    rank = {name: 1.0 / n for name in names}
    for _ in range(iterations):
        updated = {}
        dangling = sum(rank[name] for name in names if not graph[name])
        for name in names:
            total = 0.0
            for neighbour in graph[name]:
                total += rank[neighbour] / len(graph[neighbour])
            updated[name] = (1.0 - damping) / n + damping * (total + dangling / n)
        delta = sum(abs(updated[name] - rank[name]) for name in names)
        rank = updated
        if delta < tolerance:
            break
    return rank


def clustering_coefficient(graph):
    score = {}
    for name, neighbours in graph.items():
        degree = len(neighbours)
        if degree < 2:
            score[name] = 0.0
            continue
        links = 0
        for a_name in neighbours:
            for b_name in neighbours:
                if a_name < b_name and b_name in graph[a_name]:
                    links += 1
        score[name] = 2.0 * links / (degree * (degree - 1))
    return score


def degree_assortativity(graph):
    xs = []
    ys = []
    for name, neighbours in graph.items():
        for neighbour in neighbours:
            xs.append(float(len(neighbours)))
            ys.append(float(len(graph[neighbour])))
    if len(xs) < 2:
        return 0.0
    xs = np.asarray(xs)
    ys = np.asarray(ys)
    if xs.std() == 0 or ys.std() == 0:
        return 0.0
    return float(np.corrcoef(xs, ys)[0, 1])


def modularity(graph, communities, weighted=True):
    """Undirected modularity for a partition given as {node: community}.

    ``weighted=True`` evaluates the weighted modularity
    ``Q = sum_c [L_c / (2m) - (d_c / (2m)) ** 2]`` with ``L_c`` the summed
    internal edge weight, ``d_c`` the summed incident weight (strength) and
    ``2m`` the total strength.  With unit edge weights this is identical to the
    combinatorial definition.
    """
    if weighted:
        strength = strengths(graph)
        two_m = sum(strength.values())
        if two_m == 0:
            return 0.0
        totals = {}
        internal = {}
        for name, neighbours in graph.items():
            key = communities[name]
            totals[key] = totals.get(key, 0.0) + strength[name]
            for neighbour, weight in neighbours.items():
                if communities[neighbour] == key:
                    internal[key] = internal.get(key, 0.0) + weight
        score = 0.0
        for key, degree in totals.items():
            score += (internal.get(key, 0.0) / two_m) - (degree / two_m) ** 2
        return float(score)
    two_m = sum(len(neighbours) for neighbours in graph.values())
    if two_m == 0:
        return 0.0
    totals = {}
    internal = {}
    for name, neighbours in graph.items():
        key = communities[name]
        totals[key] = totals.get(key, 0) + len(neighbours)
        for neighbour in neighbours:
            if communities[neighbour] == key:
                internal[key] = internal.get(key, 0) + 1
    score = 0.0
    for key, degree in totals.items():
        score += (internal.get(key, 0) / two_m) - (degree / two_m) ** 2
    return float(score)


def greedy_communities(graph, resolution=1.0, max_merges=None, weighted=True):
    """Clauset-Newman-Moore greedy modularity with a simple O(n^2) scan.

    ``weighted=True`` maximises the weighted modularity: the gain of merging two
    communities uses the summed weight between them and the weighted degrees
    (strengths).  With unit edge weights both variants coincide.
    """
    names = list(graph)
    assignment = {name: name for name in names}
    members = {name: {name} for name in names}
    links = []
    if weighted:
        degree = strengths(graph)
        for name, neighbours in graph.items():
            for neighbour, weight in neighbours.items():
                if name < neighbour:
                    links.append((name, neighbour, weight))
    else:
        degree = {name: float(len(graph[name])) for name in names}
        for name, neighbours in graph.items():
            for neighbour in neighbours:
                if name < neighbour:
                    links.append((name, neighbour, 1.0))
    two_m = sum(degree.values())
    if two_m == 0:
        return {name: 0 for name in names}, 0.0

    def delta(a_key, b_key):
        left = members[a_key]
        right = members[b_key]
        between = 0.0
        for u, v, weight in links:
            if (u in left and v in right) or (u in right and v in left):
                between += weight
        return between / two_m - resolution * degree[a_key] * degree[b_key] / (two_m ** 2)

    merges = 0
    while True:
        best = None
        keys = sorted(members)
        for i, a_key in enumerate(keys):
            for b_key in keys[i + 1:]:
                gain = delta(a_key, b_key)
                if best is None or gain > best[0]:
                    best = (gain, a_key, b_key)
        if best is None or best[0] <= 1e-12:
            break
        _, a_key, b_key = best
        for name in members[b_key]:
            assignment[name] = a_key
        members[a_key] |= members[b_key]
        degree[a_key] += degree[b_key]
        del members[b_key]
        del degree[b_key]
        merges += 1
        if max_merges and merges >= max_merges:
            break
    labelled = {}
    for position, key in enumerate(sorted(members)):
        for name in members[key]:
            labelled[name] = position
    return labelled, modularity(graph, labelled, weighted=weighted)


def summary_statistics(graph, stats=None):
    n = len(graph)
    degrees_map = degrees(graph)
    sizes = component_sizes(graph)
    if n > 1:
        density = sum(degrees_map.values()) / (n * (n - 1))
    else:
        density = 0.0
    largest_nodes = None
    for name in sorted(graph):
        distances = bfs_distances(graph, name)
        if len(distances) == sizes[0]:
            largest_nodes = distances
            break
    diameter = 0.0
    if largest_nodes:
        for start in largest_nodes:
            local = bfs_distances(graph, start)
            diameter = max(diameter, max(local.values()))
    clustering = clustering_coefficient(graph)
    strength = strengths(graph)
    weighted_clustering = weighted_clustering_coefficient(graph)
    n_edges = float(sum(degrees_map.values()) / 2.0)
    source = stats or {}
    n_kept = float(source.get("n_kept", n_edges))
    return {
        "n_nodes": float(n),
        "n_edges": n_edges,
        "density": float(density),
        "n_components": float(len(sizes)),
        "largest_component": float(sizes[0]),
        "diameter": float(diameter),
        "average_degree": float(np.mean(list(degrees_map.values()))) if n else 0.0,
        "clustering_coefficient": float(np.mean(list(clustering.values()))) if n else 0.0,
        "assortativity": degree_assortativity(graph),
        "strength_mean": float(np.mean(list(strength.values()))) if n else 0.0,
        "weighted_clustering": float(np.mean(list(weighted_clustering.values()))) if n else 0.0,
        "weighted_transitivity": weighted_transitivity(graph),
        "weighted_assortativity": weighted_assortativity(graph),
        "n_edges_raw": float(source.get("n_rows", n_edges)),
        "n_edges_merged": float(max(n_kept - n_edges, 0.0)),
        "n_edges_self_loops": float(source.get("n_self_loops", 0)),
        "n_edges_skipped_nonpositive": float(source.get("n_nonpositive", 0)),
    }


def strengths(graph):
    """Weighted degree: the sum of incident edge weights for every node."""
    return {name: float(sum(neighbours.values())) for name, neighbours in graph.items()}


def dijkstra_distances(graph, start):
    """Shortest-path lengths where the edge weight is the distance."""
    distances = {start: 0.0}
    queue = [(0.0, start)]
    while queue:
        distance, node = heapq.heappop(queue)
        if distance > distances.get(node, math.inf):
            continue
        for neighbour, weight in graph[node].items():
            candidate = distance + weight
            if candidate < distances.get(neighbour, math.inf) - 1e-12:
                distances[neighbour] = candidate
                heapq.heappush(queue, (candidate, neighbour))
    return distances


def _weighted_shortest_paths(graph, start):
    """Dijkstra bookkeeping for Brandes weighted betweenness."""
    distances = {start: 0.0}
    counts = {start: 1.0}
    predecessors = {name: [] for name in graph}
    order = []
    settled = set()
    queue = [(0.0, start)]
    while queue:
        distance, node = heapq.heappop(queue)
        if node in settled:
            continue
        settled.add(node)
        order.append(node)
        for neighbour, weight in graph[node].items():
            candidate = distance + weight
            current = distances.get(neighbour, math.inf)
            if candidate < current - 1e-12:
                distances[neighbour] = candidate
                counts[neighbour] = counts[node]
                predecessors[neighbour] = [node]
                heapq.heappush(queue, (candidate, neighbour))
            elif abs(candidate - current) <= 1e-12:
                counts[neighbour] = counts.get(neighbour, 0.0) + counts[node]
                predecessors[neighbour].append(node)
    return order, distances, counts, predecessors


def weighted_betweenness(graph):
    """Brandes betweenness with weighted shortest paths (weights as distances)."""
    score = {name: 0.0 for name in graph}
    for source in graph:
        order, _, counts, predecessors = _weighted_shortest_paths(graph, source)
        dependency = {name: 0.0 for name in graph}
        for node in reversed(order):
            if node == source:
                continue
            coefficient = (1.0 + dependency[node]) / counts.get(node, 1.0)
            for predecessor in predecessors.get(node, ()):
                dependency[predecessor] += counts.get(predecessor, 1.0) * coefficient
            score[node] += dependency[node]
    n = len(graph)
    if n > 2:
        for name in score:
            score[name] *= 1.0 / ((n - 1) * (n - 2))
    return score


def weighted_closeness(graph):
    """Closeness from weighted shortest paths (networkx wf_improved convention)."""
    n = len(graph)
    score = {}
    for name in graph:
        distances = dijkstra_distances(graph, name)
        reachable = len(distances) - 1
        total = float(sum(distances.values()))
        if n <= 1 or total <= 0.0:
            score[name] = 0.0
        else:
            score[name] = (reachable / total) * (reachable / (n - 1))
    return score


def weighted_eigenvector(graph, iterations=500, tolerance=1e-12):
    """Leading eigenvector of the weighted adjacency matrix (L2 normalised)."""
    names = list(graph)
    index = {name: position for position, name in enumerate(names)}
    n = len(names)
    vector = np.full(n, 1.0 / math.sqrt(n))
    for _ in range(iterations):
        updated = np.zeros(n)
        for name, neighbours in graph.items():
            for neighbour, weight in neighbours.items():
                updated[index[name]] += weight * vector[index[neighbour]]
        norm = float(np.linalg.norm(updated))
        if norm == 0.0:
            return {name: 0.0 for name in names}
        updated /= norm
        if float(np.abs(updated - vector).sum()) < tolerance:
            vector = updated
            break
        vector = updated
    return {name: float(vector[index[name]]) for name in names}


def weighted_pagerank(graph, damping=0.85, iterations=500, tolerance=1e-12):
    """PageRank on the weighted graph, transitions proportional to edge weight."""
    names = list(graph)
    n = len(names)
    strength = strengths(graph)
    rank = {name: 1.0 / n for name in names}
    for _ in range(iterations):
        dangling = sum(rank[name] for name in names if strength[name] == 0.0)
        updated = {}
        for name in names:
            total = 0.0
            for neighbour, weight in graph[name].items():
                if strength[neighbour] > 0.0:
                    total += weight * rank[neighbour] / strength[neighbour]
            updated[name] = (1.0 - damping) / n + damping * (total + dangling / n)
        delta = sum(abs(updated[name] - rank[name]) for name in names)
        rank = updated
        if delta < tolerance:
            break
    return rank


def _triangles(graph):
    """Map each node to the weight triples of the triangles it takes part in."""
    triangles = {}
    for name, neighbours in graph.items():
        ordered = sorted(neighbours)
        triples = []
        for position, left in enumerate(ordered):
            for right in ordered[position + 1:]:
                if right in graph[left]:
                    triples.append((neighbours[left], neighbours[right], graph[left][right]))
        triangles[name] = triples
    return triangles


def weighted_clustering_coefficient(graph):
    """Onnela et al. weighted local clustering (weights scaled by the maximum)."""
    maximum = max((weight for neighbours in graph.values()
                   for weight in neighbours.values()), default=0.0)
    triangles = _triangles(graph)
    score = {}
    for name, neighbours in graph.items():
        degree = len(neighbours)
        if degree < 2 or maximum <= 0.0:
            score[name] = 0.0
            continue
        total = 0.0
        for w_left, w_right, w_base in triangles[name]:
            total += ((w_left / maximum) * (w_right / maximum) * (w_base / maximum)) ** (1.0 / 3.0)
        score[name] = 2.0 * total / (degree * (degree - 1))
    return score


def weighted_transitivity(graph):
    """Weighted global clustering: 3 * triangle weight / number of wedges."""
    maximum = max((weight for neighbours in graph.values()
                   for weight in neighbours.values()), default=0.0)
    if maximum <= 0.0:
        return 0.0
    triangles = _triangles(graph)
    total = 0.0
    wedges = 0.0
    for name, neighbours in graph.items():
        degree = len(neighbours)
        wedges += degree * (degree - 1) / 2.0
        for w_left, w_right, w_base in triangles[name]:
            total += ((w_left / maximum) * (w_right / maximum) * (w_base / maximum)) ** (1.0 / 3.0)
    if wedges == 0.0:
        return 0.0
    return float(total / wedges)


def weighted_assortativity(graph):
    """Pearson correlation of the weighted degrees at both ends of every edge."""
    strength = strengths(graph)
    xs = []
    ys = []
    for name, neighbours in graph.items():
        for neighbour in neighbours:
            xs.append(strength[name])
            ys.append(strength[neighbour])
    if len(xs) < 2:
        return 0.0
    xs = np.asarray(xs)
    ys = np.asarray(ys)
    if xs.std() == 0 or ys.std() == 0:
        return 0.0
    return float(np.corrcoef(xs, ys)[0, 1])
