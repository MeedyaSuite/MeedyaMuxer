/*
 * convex_hull_mw.c: convex hull of a small set of 2D points (Andrew's monotone chain).
 * Copyright (c) 2026 MWBM Partners. All rights reserved.
 *
 * Written by MWBM Partners from the textbook method (D-312). It replaces, at build time, the file
 * convex_hull.c in the Alliance for Open Media renderer (oar), whose licence could not be established. The
 * author of this file did not read the replaced file; the only inputs were the declaration in convex_hull.h and
 * the way vbap_panner_2d.c calls the function.
 *
 * Contract used by the caller (vbap_panner_2d.c):
 *   - in[0..n-1] are the points; out receives the hull corners; *k receives how many.
 *   - Every out point is an exact copy of one of the in points (the caller finds each one again by comparing
 *     coordinates for equality).
 *   - The corners come out in counter-clockwise order, starting from the point with the smallest x (smallest y
 *     on a tie).
 *   - Points on a hull edge that are not corners, and repeated points, are left out.
 *   - out must have room for n points.
 * Returns the number of corners, or -1 (with *k set to 0) if the arguments are invalid or memory runs out.
 */
#include <stdlib.h>

#include "convex_hull.h"

/* Order points by x, then by y. */
static int mw_compare_points(const void *a, const void *b) {
  const struct Point *p = (const struct Point *)a;
  const struct Point *q = (const struct Point *)b;
  if (p->x < q->x) return -1;
  if (p->x > q->x) return 1;
  if (p->y < q->y) return -1;
  if (p->y > q->y) return 1;
  return 0;
}

/* Cross product of (a to b) and (a to c): positive when a, b, c turn counter-clockwise. */
static double mw_cross(const struct Point *a, const struct Point *b,
                       const struct Point *c) {
  return ((double)b->x - (double)a->x) * ((double)c->y - (double)a->y) -
         ((double)b->y - (double)a->y) * ((double)c->x - (double)a->x);
}

int convexHull(struct Point in[], int n, struct Point out[], int *k) {
  struct Point *sorted, *chain;
  int count = 0, unique = 0, lower_size, i;

  if (!k) return -1;
  *k = 0;
  if (!in || !out || n <= 0) return -1;

  /* One buffer: the sorted points (n) followed by the chain being built (n + 1, because the first point is
   * written twice before the repeat is dropped). */
  sorted = (struct Point *)malloc((size_t)(2 * n + 1) * sizeof(struct Point));
  if (!sorted) return -1;
  chain = sorted + n;
  for (i = 0; i < n; ++i) sorted[i] = in[i];
  qsort(sorted, (size_t)n, sizeof(struct Point), mw_compare_points);

  /* Drop repeated points (they are next to each other after sorting). */
  for (i = 0; i < n; ++i) {
    if (unique == 0 || mw_compare_points(&sorted[unique - 1], &sorted[i]) != 0)
      sorted[unique++] = sorted[i];
  }

  if (unique < 3) {
    /* One or two distinct points: they are the whole hull. */
    for (i = 0; i < unique; ++i) out[count++] = sorted[i];
    free(sorted);
    *k = count;
    return count;
  }

  /* Lower hull, left to right: keep only counter-clockwise turns. */
  for (i = 0; i < unique; ++i) {
    while (count >= 2 &&
           mw_cross(&chain[count - 2], &chain[count - 1], &sorted[i]) <= 0)
      --count;
    chain[count++] = sorted[i];
  }
  /* Upper hull, right to left. The last point added is the first point again and is dropped below. */
  lower_size = count + 1;
  for (i = unique - 2; i >= 0; --i) {
    while (count >= lower_size &&
           mw_cross(&chain[count - 2], &chain[count - 1], &sorted[i]) <= 0)
      --count;
    chain[count++] = sorted[i];
  }
  --count;

  for (i = 0; i < count; ++i) out[i] = chain[i];
  free(sorted);
  *k = count;
  return count;
}
