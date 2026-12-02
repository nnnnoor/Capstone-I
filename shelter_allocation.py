"""
Shelter allocation prototype
============================

Assigns evacuating households to shelters using:
  * where they live        (lat/lon -> great-circle distance to each shelter)
  * household size         (families are never split; capacity is in people)
  * pets                   (needs a pet-friendly shelter; optional fallback)
  * special medical needs  (hard requirement: special-needs shelter only)
  * priority               (e.g. mandatory-evac zone, elderly -> placed first)

Pipeline
--------
1. load_shelters()  - reads any mix of the county CSVs (Miami-Dade, Hillsborough,
                      Manatee) or the combined file and normalizes them into one
                      schema, dropping rows that can't be used.
2. ShelterAllocator - greedy "most-constrained-first" assignment with a
                      load-balancing cost, then a repair pass that bumps already
                      placed households to free space for unplaced ones.

Keeping families together makes this a bin-packing / generalized-assignment
problem (NP-hard), so this is a heuristic. It's fast (O(H * S)) and gets
close to optimal on realistic loads.

Usage
-----
  python shelter_allocation.py county1.csv county2.csv ... --demo 20000
  python shelter_allocation.py shelters.csv --households hh.csv --out assignments.csv

households CSV columns: id,lat,lon,size,has_pets,special_needs,priority
(only id/lat/lon/size are required)

Stdlib only, no dependencies.
"""
from __future__ import annotations

import argparse
import csv
import math
import random
from collections import defaultdict
from dataclasses import dataclass, field

# Rough Florida bounding box, used to catch bad/swapped coordinates.
FL_LAT = (24.3, 31.1)
FL_LON = (-87.7, -79.8)


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #
@dataclass
class Shelter:
    id: str
    name: str
    county: str
    lat: float
    lon: float
    capacity: int
    pet_friendly: bool
    special_needs: bool
    status: str = ""
    occupied: int = 0

    @property
    def remaining(self) -> int:
        return self.capacity - self.occupied

    @property
    def utilization(self) -> float:
        return self.occupied / self.capacity if self.capacity else 1.0


@dataclass
class Household:
    id: str
    lat: float
    lon: float
    size: int
    has_pets: bool = False
    special_needs: bool = False
    priority: int = 0  # higher = placed earlier


@dataclass
class AllocationResult:
    assignments: dict[str, str] = field(default_factory=dict)       # hh_id -> shelter_id
    distances: dict[str, float] = field(default_factory=dict)       # hh_id -> km
    notes: dict[str, str] = field(default_factory=dict)             # hh_id -> warning
    unassigned: dict[str, str] = field(default_factory=dict)        # hh_id -> reason


# --------------------------------------------------------------------------- #
# Cleaning / loading
# --------------------------------------------------------------------------- #
def _num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def _flag(v) -> bool:
    return str(v).strip().lower() in {"1", "true", "yes", "y"}


def load_shelters(
    paths: list[str],
    *,
    include_post_impact_only: bool = False,
    default_capacity: int | None = None,
    capacity_buffer: float = 0.0,
    open_only: bool = False,
) -> tuple[list[Shelter], list[tuple[str, str]]]:
    """
    Normalize the county CSVs into Shelter objects.

    Cleaning rules (all three source schemas differ):
      * capacity: Hillsborough ReportedAvailabiliy (live seats) > ShelterCapacity,
                  Miami-Dade EvacuationCapacity, Manatee RiskCapacity
                  (HostReceptionCapacity is for out-of-county evacuees; ignored).
      * Miami-Dade FacilityUsage == POST rows are post-storm homeless/recovery
        sites, not evacuation shelters -> dropped unless include_post_impact_only.
      * rows with no name, bad coordinates, or no capacity are dropped
        (unless default_capacity is given).
      * flags: "1"/"true" -> True; blanks/"UNK" -> False. Names containing
        "pet friendly" / "special needs" also set the flag (Miami-Dade encodes
        it that way).
      * county names normalized ("Hillsborough County" -> "Hillsborough").
      * duplicates removed by ShelterID and by (name, ~10 m location).
      * zip codes / addresses are ignored (several Manatee zips are typos);
        we route on lat/lon only.
      * capacity_buffer: hold back a fraction of seats (e.g. 0.1 for walk-ins).
      * open_only: skip shelters whose status isn't OPEN. Every row in the
        current files is CLOSED, so this is off by default for planning runs.
    """
    shelters: list[Shelter] = []
    dropped: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    seen_keys: set[tuple] = set()

    for path in paths:
        with open(path, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                sid = (row.get("ShelterID") or "").strip()
                name = (row.get("ShelterName") or "").strip()
                label = name or sid or "<blank row>"

                if not name:
                    dropped.append((label, "no shelter name"))
                    continue

                lat, lon = _num(row.get("Latitude")), _num(row.get("Longitude"))
                if lat is None or lon is None or not (
                    FL_LAT[0] <= lat <= FL_LAT[1] and FL_LON[0] <= lon <= FL_LON[1]
                ):
                    dropped.append((label, "missing/invalid coordinates"))
                    continue

                usage = (row.get("FacilityUsage") or "").strip().upper()
                if usage == "POST" and not include_post_impact_only:
                    dropped.append((label, "post-impact only (not an evac shelter)"))
                    continue

                status = (row.get("ShelterStatus") or "").strip().upper()
                if open_only and status != "OPEN":
                    dropped.append((label, f"status {status or 'unknown'}"))
                    continue

                cap_fields = ["ReportedAvailabiliy", "ShelterCapacity",
                              "EvacuationCapacity", "RiskCapacity"]
                if include_post_impact_only:
                    cap_fields.append("PostImpactCapacity")
                capacity = None
                for key in cap_fields:
                    v = _num(row.get(key))
                    if v and v > 0:
                        capacity = int(v)
                        break
                if capacity is None:
                    if default_capacity is None:
                        dropped.append((label, "no capacity listed"))
                        continue
                    capacity = default_capacity
                capacity = int(capacity * (1 - capacity_buffer))

                key = (name.lower(), round(lat, 4), round(lon, 4))
                if (sid and sid in seen_ids) or key in seen_keys:
                    dropped.append((label, "duplicate"))
                    continue
                seen_ids.add(sid)
                seen_keys.add(key)

                lname = name.lower()
                shelters.append(Shelter(
                    id=sid or f"auto-{len(shelters)}",
                    name=name,
                    county=(row.get("County") or "").replace("County", "").strip(),
                    lat=lat,
                    lon=lon,
                    capacity=capacity,
                    pet_friendly=_flag(row.get("PetFriendly")) or "pet friendly" in lname,
                    special_needs=_flag(row.get("SpecialNeeds")) or "special needs" in lname,
                    status=status,
                ))
    return shelters, dropped


def load_households(path: str) -> list[Household]:
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            out.append(Household(
                id=row["id"],
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                size=max(1, int(row["size"])),
                has_pets=_flag(row.get("has_pets", "")),
                special_needs=_flag(row.get("special_needs", "")),
                priority=int(row.get("priority") or 0),
            ))
    return out


# --------------------------------------------------------------------------- #
# Allocation
# --------------------------------------------------------------------------- #
def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class ShelterAllocator:
    """
    Parameters
    ----------
    max_distance_km   : don't send anyone farther than this.
    load_weight       : 0 = pure nearest-shelter; higher spreads people out so
                        the closest shelters don't fill first and strand
                        later arrivals. cost = dist * (1 + load_weight * util_after)
    allow_pet_fallback: if no pet-friendly shelter fits, place the household in
                        a regular shelter and flag it (vs. leaving unassigned).
    repair_passes     : how many times to run the bump-to-make-room repair.
    """

    def __init__(self, shelters: list[Shelter], *, max_distance_km: float = 40.0,
                 load_weight: float = 0.5, allow_pet_fallback: bool = True,
                 repair_passes: int = 2, repair_top_k: int = 5):
        self.shelters = {s.id: s for s in shelters}
        self.max_distance_km = max_distance_km
        self.load_weight = load_weight
        self.allow_pet_fallback = allow_pet_fallback
        self.repair_passes = repair_passes
        self.repair_top_k = repair_top_k  # nearest shelters to try per unplaced hh

    # -- candidate generation ------------------------------------------------
    def _candidates(self, hh: Household, strict_pets: bool) -> list[tuple[float, Shelter]]:
        out = []
        for s in self.shelters.values():
            if hh.special_needs and not s.special_needs:
                continue
            if strict_pets and hh.has_pets and not s.pet_friendly:
                continue
            if s.capacity < hh.size:
                continue
            d = haversine_km(hh.lat, hh.lon, s.lat, s.lon)
            if d <= self.max_distance_km:
                out.append((d, s))
        out.sort(key=lambda t: t[0])
        return out

    def _cost(self, dist: float, s: Shelter, size: int) -> float:
        util_after = (s.occupied + size) / s.capacity
        return dist * (1 + self.load_weight * util_after)

    # -- main entry ----------------------------------------------------------
    def allocate(self, households: list[Household]) -> AllocationResult:
        res = AllocationResult()
        self._hh = {h.id: h for h in households}
        self._cands: dict[str, list[tuple[float, Shelter]]] = {}
        self._members: dict[str, set[str]] = defaultdict(set)  # shelter -> hh ids

        for h in households:
            cands = self._candidates(h, strict_pets=True)
            if not cands and h.has_pets and self.allow_pet_fallback:
                cands = self._candidates(h, strict_pets=False)
                if cands:
                    res.notes[h.id] = "no pet-friendly shelter in range; pet arrangements needed"
            self._cands[h.id] = cands
        # cached distance lookup: hh_id -> {shelter_id: km}
        self._dist = {hid: {s.id: d for d, s in c} for hid, c in self._cands.items()}

        # Most-constrained first: priority, special needs, fewest options,
        # biggest families (first-fit-decreasing style).
        order = sorted(households, key=lambda h: (
            -h.priority, not h.special_needs, len(self._cands[h.id]), -h.size))

        for h in order:
            if not self._cands[h.id]:
                res.unassigned[h.id] = self._why_no_candidates(h)
                continue
            best = None
            for d, s in self._cands[h.id]:
                if s.remaining >= h.size:
                    c = self._cost(d, s, h.size)
                    if best is None or c < best[0]:
                        best = (c, d, s)
            if best:
                self._place(h, best[2], best[1], res)
            else:
                res.unassigned[h.id] = "all eligible shelters in range are full"

        for _ in range(self.repair_passes):
            if not self._repair(res):
                break
        return res

    def _why_no_candidates(self, h: Household) -> str:
        if h.special_needs:
            return f"no special-needs shelter within {self.max_distance_km:g} km"
        if h.has_pets and not self.allow_pet_fallback:
            return f"no pet-friendly shelter within {self.max_distance_km:g} km"
        return f"no shelter within {self.max_distance_km:g} km"

    def _place(self, h, s, dist, res):
        s.occupied += h.size
        self._members[s.id].add(h.id)
        res.assignments[h.id] = s.id
        res.distances[h.id] = dist

    def _unplace(self, h, res):
        s = self.shelters[res.assignments.pop(h.id)]
        s.occupied -= h.size
        self._members[s.id].discard(h.id)
        res.distances.pop(h.id, None)

    # -- repair: ejection chain of depth 1 -----------------------------------
    def _repair(self, res: AllocationResult) -> bool:
        """
        For each unplaced household, try its nearest full shelters: move some
        current occupants to *other* shelters with room (cheapest extra
        distance first) until there's space. Returns True if anything moved.
        """
        improved = False
        # target shelter -> smallest `need` that already failed. Valid until
        # something moves, so we don't rescan the same full shelters.
        failed: dict[str, int] = {}
        for hid in sorted(list(res.unassigned), key=lambda i: -self._hh[i].size):
            h = self._hh[hid]
            if not self._cands[hid]:
                continue
            for d_target, target in self._cands[hid][: self.repair_top_k]:
                need = h.size - target.remaining
                if need <= 0:  # space opened up since the first pass
                    plan = []
                else:
                    if failed.get(target.id, math.inf) <= need:
                        continue
                    plan = self._find_movers(target, need)
                    if plan is None:
                        failed[target.id] = need
                        continue
                for mover, dest, d_new in plan:
                    self._unplace(mover, res)
                    self._place(mover, dest, d_new, res)
                self._place(h, target, d_target, res)
                del res.unassigned[hid]
                improved = True
                failed.clear()
                break
        return improved

    def _find_movers(self, target: Shelter, need: int):
        options = []
        for mid in self._members[target.id]:
            m = self._hh[mid]
            d_cur = self._dist[mid][target.id]
            for d_new, alt in self._cands[mid]:
                if alt.id != target.id and alt.remaining >= m.size:
                    options.append((d_new - d_cur, m, alt, d_new))
                    break  # nearest alternative is enough
        options.sort(key=lambda t: t[0])

        plan, freed, reserved = [], 0, defaultdict(int)
        for _, m, alt, d_new in options:
            if alt.remaining - reserved[alt.id] < m.size:
                continue
            plan.append((m, alt, d_new))
            reserved[alt.id] += m.size
            freed += m.size
            if freed >= need:
                return plan
        return None


# --------------------------------------------------------------------------- #
# Reporting / demo
# --------------------------------------------------------------------------- #
def summarize(res: AllocationResult, households: list[Household], shelters: list[Shelter]):
    hh = {h.id: h for h in households}
    people = sum(h.size for h in households)
    placed = sum(hh[i].size for i in res.assignments)
    dists = sorted(res.distances.values())
    print(f"\nHouseholds: {len(households):,}  People: {people:,}")
    print(f"Placed:     {len(res.assignments):,} households / {placed:,} people "
          f"({placed / people:.1%})")
    if dists:
        print(f"Distance km: mean {sum(dists) / len(dists):.1f}, "
              f"median {dists[len(dists) // 2]:.1f}, max {dists[-1]:.1f}")
    print(f"Flagged (pet fallback): {len(res.notes):,}")
    reasons = defaultdict(int)
    for r in res.unassigned.values():
        reasons[r] += 1
    for r, n in sorted(reasons.items(), key=lambda t: -t[1]):
        print(f"Unassigned - {r}: {n:,}")

    by_county = defaultdict(lambda: [0, 0])
    for s in shelters:
        by_county[s.county][0] += s.occupied
        by_county[s.county][1] += s.capacity
    print("\nUtilization by county:")
    for c, (occ, cap) in sorted(by_county.items()):
        print(f"  {c:<14} {occ:>7,} / {cap:>7,}  ({occ / cap:.0%})")


def write_assignments(path, res: AllocationResult, households, shelters):
    smap = {s.id: s for s in shelters}
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["household_id", "size", "shelter_id", "shelter_name",
                    "distance_km", "status", "note"])
        for h in households:
            if h.id in res.assignments:
                s = smap[res.assignments[h.id]]
                w.writerow([h.id, h.size, s.id, s.name,
                            f"{res.distances[h.id]:.2f}", "ASSIGNED",
                            res.notes.get(h.id, "")])
            else:
                w.writerow([h.id, h.size, "", "", "", "UNASSIGNED",
                            res.unassigned.get(h.id, "")])


def synthetic_households(shelters: list[Shelter], n: int, seed: int = 7) -> list[Household]:
    """Households scattered around shelter locations (~10 km jitter)."""
    rng = random.Random(seed)
    sizes, weights = [1, 2, 3, 4, 5, 6, 7], [28, 34, 15, 13, 6, 3, 1]
    out = []
    for i in range(n):
        s = rng.choice(shelters)
        out.append(Household(
            id=f"HH{i:06d}",
            lat=s.lat + rng.gauss(0, 0.09),
            lon=s.lon + rng.gauss(0, 0.09),
            size=rng.choices(sizes, weights)[0],
            has_pets=rng.random() < 0.25,
            special_needs=rng.random() < 0.03,
            priority=1 if rng.random() < 0.2 else 0,  # e.g. zone A evacuees
        ))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shelter_csvs", nargs="+")
    ap.add_argument("--households", help="households CSV")
    ap.add_argument("--demo", type=int, default=0, help="generate N synthetic households")
    ap.add_argument("--max-km", type=float, default=40.0)
    ap.add_argument("--load-weight", type=float, default=0.5)
    ap.add_argument("--buffer", type=float, default=0.0, help="fraction of seats to hold back")
    ap.add_argument("--no-pet-fallback", action="store_true")
    ap.add_argument("--open-only", action="store_true")
    ap.add_argument("--out", help="write assignments CSV here")
    args = ap.parse_args()

    shelters, dropped = load_shelters(args.shelter_csvs, capacity_buffer=args.buffer,
                                      open_only=args.open_only)
    print(f"Loaded {len(shelters)} usable shelters, dropped {len(dropped)}:")
    for name, why in dropped:
        print(f"  - {name}: {why}")

    if args.households:
        households = load_households(args.households)
    elif args.demo:
        households = synthetic_households(shelters, args.demo)
    else:
        ap.error("pass --households FILE or --demo N")

    alloc = ShelterAllocator(shelters, max_distance_km=args.max_km,
                             load_weight=args.load_weight,
                             allow_pet_fallback=not args.no_pet_fallback)
    res = alloc.allocate(households)
    summarize(res, households, shelters)
    if args.out:
        write_assignments(args.out, res, households, shelters)
        print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
