# 02. Hierarchies and recursive CTEs

A park's irrigation map stores each point and its immediate upstream point.
Crews report how much water was delivered directly at each point and how
much was delivered across its whole branch. A manifold can feed several
outlets and also supply a crew directly. Some branches end sooner than others.

By the end of this chapter, you should be able to map a node to its
ancestors, explain what makes a recursive walk stop, and check that each
delivery contributes once to each subtree it belongs to. Read
[Row grain, joins, and aggregation](01-grain-joins-and-aggregation.md) first.

Start PostgreSQL using the [module setup](../README.md#setup). From the
module directory, open one session with
`docker compose exec postgres psql -U sandbox -d sandbox`.
Run the SQL blocks in order in that session. The examples use temporary
objects and work without the module seed data.

```sql
BEGIN;

CREATE TEMP TABLE irrigation_points (
    point_id integer PRIMARY KEY,
    point_name text NOT NULL,
    upstream_id integer REFERENCES irrigation_points (point_id)
);

CREATE TEMP TABLE water_deliveries (
    delivery_id integer PRIMARY KEY,
    point_id integer NOT NULL REFERENCES irrigation_points (point_id),
    litres integer NOT NULL
);

INSERT INTO irrigation_points (point_id, point_name, upstream_id) VALUES
    (10, 'Hill intake', NULL),
    (11, 'Hill manifold', 10),
    (12, 'Entry outlet', 10),
    (13, 'Orchard outlet', 11),
    (14, 'Greenhouse outlet', 11),
    (20, 'Pond intake', NULL);

INSERT INTO water_deliveries (delivery_id, point_id, litres) VALUES
    (101, 10, 20),
    (102, 11, 12),
    (103, 12, 9),
    (104, 13, 15),
    (105, 13, 15);
```

`irrigation_points` has one row per point. Each row stores its parent in
`upstream_id`, so this representation is called an **adjacency list**.
A null parent identifies a root. The primary key and nullable foreign key
give each point either one existing parent or no parent. The two roots here
form a forest of two trees. `water_deliveries` has one row per delivery,
each attached to exactly one point.
[PostgreSQL 16 foreign keys](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-FK)

```text
10 Hill intake
├── 11 Hill manifold
│   ├── 13 Orchard outlet
│   └── 14 Greenhouse outlet
└── 12 Entry outlet

20 Pond intake
```

## Fixed-depth self-joins

Use a fixed number of self-joins when the reporting rule asks for an
ancestor a known number of edges away. Each alias represents a role in
the path. Start with one row per point, join its parent, then join the
parent of that row. Both joins match at most one row because they target
the primary key. The left joins keep all six starting points and expose
missing ancestors as `NULL`.
[PostgreSQL 16 joined tables](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-JOIN)

```sql
SELECT point.point_id,
       parent.point_id AS parent_id,
       grandparent.point_id AS grandparent_id
FROM irrigation_points AS point
LEFT JOIN irrigation_points AS parent
    ON parent.point_id = point.upstream_id
LEFT JOIN irrigation_points AS grandparent
    ON grandparent.point_id = parent.upstream_id
ORDER BY point.point_id;
```

| point_id | parent_id | grandparent_id |
| ---: | ---: | ---: |
| 10 | NULL | NULL |
| 11 | 10 | NULL |
| 12 | 10 | NULL |
| 13 | 11 | 10 |
| 14 | 11 | 10 |
| 20 | NULL | NULL |

Hill intake is two edges above Orchard outlet and one edge above Entry
outlet. The grandparent column answers the two-edge question for both.
If a report needs the root from any starting depth, follow parents until
the current point has no parent. This also gives a root point its own root
ID. Inner joins for a fixed number of edges are appropriate when the
input is guaranteed to have all those ancestors or when the report
deliberately excludes points with shorter paths.

## Walking a tree with a recursive CTE

Choose the anchor rows and direction together. Walking **up** from each
point gives that point's chain of ancestors. Walking **down** from a
selected point gives the members of its subtree. Each walk can include its
starting point at zero hops, which lets a branch total include deliveries
attached directly to the branch's first point.

For the upward walk, keep the starting `point_id` and the current
`ancestor_id` in separate columns. The **anchor** starts once at each point
with zero hops. The **recursive term** replaces the current ancestor with
its parent, keeps the same starting point, and adds one hop. The resulting
grain is one row per `(point_id, ancestor_id)` in this forest, including a
point's pairing with itself. Save the query as a temporary view so the
report can reuse the mapping later in this session.

```sql
CREATE TEMP VIEW point_ancestors AS
WITH RECURSIVE walk (point_id, ancestor_id, upstream_id, hops) AS (
    SELECT point_id, point_id, upstream_id, 0
    FROM irrigation_points

    UNION ALL

    SELECT walk.point_id, parent.point_id, parent.upstream_id, walk.hops + 1
    FROM walk
    JOIN irrigation_points AS parent ON parent.point_id = walk.upstream_id
)
SELECT point_id, ancestor_id, upstream_id, hops
FROM walk;

SELECT point_id, ancestor_id, upstream_id, hops
FROM point_ancestors
ORDER BY point_id, hops;
```

| point_id | ancestor_id | upstream_id | hops |
| ---: | ---: | ---: | ---: |
| 10 | 10 | NULL | 0 |
| 11 | 11 | 10 | 0 |
| 11 | 10 | NULL | 1 |
| 12 | 12 | 10 | 0 |
| 12 | 10 | NULL | 1 |
| 13 | 13 | 11 | 0 |
| 13 | 11 | 10 | 1 |
| 13 | 10 | NULL | 2 |
| 14 | 14 | 11 | 0 |
| 14 | 11 | 10 | 1 |
| 14 | 10 | NULL | 2 |
| 20 | 20 | NULL | 0 |

PostgreSQL builds a working set from the anchor. Each iteration feeds
only the latest working set to the recursive term and uses that term's
output as the next set. For this query the anchor produces six rows,
the first iteration produces four, and the second produces two.
The next set is empty, so evaluation stops. The final `ORDER BY` arranges
the accumulated rows for inspection.
[PostgreSQL 16 recursive queries](https://www.postgresql.org/docs/16/queries-with.html#QUERIES-WITH-RECURSIVE)

A chain stops at a root because a null `upstream_id` cannot match a parent
ID. Keeping only rows whose current ancestor has a null `upstream_id`
would give a one-root-per-point map in this forest. Orchard outlet reaches
Hill intake in two hops. Pond intake is already at its own root at zero
hops. This works at any depth as long as every chain reaches a root.

The foreign key enforces that each non-null parent exists. Two points
can still refer to each other, so acyclicity is a separate condition.
A walk through a cycle with `UNION ALL` keeps generating rows.
`UNION` compares whole rows, so a changing `hops` value can prevent it
from eliminating repeated visits. If cycles are possible, track the
visited IDs along each path or use PostgreSQL's `CYCLE` clause to mark a
revisit and stop that branch. Cycle-marked rows signal invalid input for
a tree report.
[PostgreSQL 16 cycle detection](https://www.postgresql.org/docs/16/queries-with.html#QUERIES-WITH-CYCLE)

To inspect one branch, anchor at Hill manifold and reverse the join.
Now the next point's `upstream_id` matches the current ID. A point can
yield several children in one iteration. This walk emits one row per
member of the selected subtree and finishes each path where there are
no children.

```sql
WITH RECURSIVE branch (point_id, hops) AS (
    SELECT point_id, 0
    FROM irrigation_points
    WHERE point_id = 11

    UNION ALL

    SELECT child.point_id, branch.hops + 1
    FROM branch
    JOIN irrigation_points AS child ON child.upstream_id = branch.point_id
)
SELECT point_id, hops
FROM branch
ORDER BY hops, point_id;
```

| point_id | hops |
| ---: | ---: |
| 11 | 0 |
| 13 | 1 |
| 14 | 1 |

## Structural leaves and subtree totals

A **leaf** is a point with no children. Test for the absence of a row
whose parent is that point, including when the point is itself a root.
This preserves one row per point as branches grow to different depths.
[PostgreSQL 16 `EXISTS`](https://www.postgresql.org/docs/16/functions-subquery.html#FUNCTIONS-SUBQUERY-EXISTS)

```sql
SELECT point.point_id,
       NOT EXISTS (
           SELECT 1
           FROM irrigation_points AS child
           WHERE child.upstream_id = point.point_id
       ) AS is_leaf
FROM irrigation_points AS point
ORDER BY point.point_id;
```

| point_id | is_leaf |
| ---: | --- |
| 10 | f |
| 11 | f |
| 12 | t |
| 13 | t |
| 14 | t |
| 20 | t |

Entry outlet is a leaf one edge from its root. Orchard and Greenhouse
outlets are leaves two edges from theirs. Pond intake is both a root and
a leaf. The status describes the links between points. Hill manifold has
children and receives a direct delivery, and the Greenhouse outlet is a
leaf with no deliveries.

For a branch total, sum deliveries at every member point, including the
point at the head of the branch. The upward map already identifies every
branch to which a member belongs. First reduce the deliveries to one
direct total per point. Then join that amount to each matching ancestor
and group by the ancestor ID.

| Stage | One row per | Population |
| --- | --- | --- |
| `point_ancestors` | `(point_id, ancestor_id)` | Each point paired with itself and its ancestors |
| `direct_deliveries` | `point_id` | Points with at least one delivery |
| `subtree_deliveries` | `ancestor_id` | All points, each considered as the head of a branch |
| Final report | `point_id` | All points |

```sql
WITH direct_deliveries AS (
    SELECT point_id, SUM(litres) AS direct_litres
    FROM water_deliveries
    GROUP BY point_id
),
subtree_deliveries AS (
    SELECT map.ancestor_id, COALESCE(SUM(direct.direct_litres), 0) AS subtree_litres
    FROM point_ancestors AS map
    LEFT JOIN direct_deliveries AS direct ON direct.point_id = map.point_id
    GROUP BY map.ancestor_id
)
SELECT point.point_id,
       COALESCE(direct.direct_litres, 0) AS direct_litres,
       subtree.subtree_litres
FROM irrigation_points AS point
LEFT JOIN direct_deliveries AS direct ON direct.point_id = point.point_id
JOIN subtree_deliveries AS subtree ON subtree.ancestor_id = point.point_id
ORDER BY point.point_id;
```

| point_id | direct_litres | subtree_litres |
| ---: | ---: | ---: |
| 10 | 20 | 71 |
| 11 | 12 | 42 |
| 12 | 9 | 9 |
| 13 | 30 | 30 |
| 14 | 0 | 0 |
| 20 | 0 | 0 |

The two 15 L deliveries at Orchard outlet are separate events, so its
direct total is 30 L. That amount appears once in each of the totals for
Orchard outlet, Hill manifold, and Hill intake. Hill intake adds the
direct deliveries at itself, Hill manifold, and Entry outlet to reach
71 L. The self-pair keeps Greenhouse outlet and Pond intake in the
grouped result even without deliveries. `COALESCE` supplies zero where
the sum has no non-null input.
[PostgreSQL 16 aggregate functions](https://www.postgresql.org/docs/16/functions-aggregate.html#FUNCTIONS-AGGREGATE-TABLE)

Check the map's expected key before joining amounts to it. A repeated
`(point_id, ancestor_id)` pair would repeat that point's direct total
within the same ancestor's sum. This query should return zero rows.

```sql
SELECT point_id, ancestor_id, COUNT(*) AS rows_per_pair
FROM point_ancestors
GROUP BY point_id, ancestor_id
HAVING COUNT(*) > 1;
```

Reconcile whole-network deliveries using only root subtree totals. The
roots' subtrees are disjoint, so their totals sum to the original 71 L.
Totals at arbitrary points may overlap. Adding both Hill intake's and
Hill manifold's subtree totals would count the manifold's branch twice.

### Self-check

1. If a 5 L delivery is recorded at Greenhouse outlet, which direct and
   subtree totals change? Does any leaf status change?
2. If Orchard outlet gains a child with no deliveries, how do Orchard's
   leaf status and Hill intake's subtree total change?

<details>
<summary>Check your reasoning</summary>

1. Greenhouse outlet's direct and subtree totals become 5 L. The subtree
   totals for Hill manifold and Hill intake become 47 L and 76 L. All leaf
   statuses stay the same because no links changed.
2. Orchard outlet becomes a nonleaf and its new child is a leaf. Hill
   intake stays at 71 L because no delivery was added.

</details>

When you finish, roll back the fixture or close the session.

```sql
ROLLBACK;
```

[Back to the lecture index](../Lectures.md)
