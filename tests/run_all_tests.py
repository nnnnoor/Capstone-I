
"""Automated testing for the Emergency Shelter Allocation Algorithm.

Required files:
    shelter_allocation.py
    FloridaShelters.csv
    test_households_8.csv
    test_shelters_capacity.csv
    test_household_capacity.csv
    test_shelters_closed.csv
    test_household_closed.csv
    test_household_no_match.csv

Run:
    'python tests/run_all_tests.py' at root level

Final outputs:
    test_summary.csv
    all_household_assignments.csv
"""

import csv
import subprocess
import sys
import tempfile
from pathlib import Path


TEST_DIR = Path(__file__).resolve().parent
BASE_DIR = TEST_DIR.parent
DATA_DIR = BASE_DIR / "data"

TESTS = [
    {
        "id": "TC-01",
        "name": "Baseline allocation",
        "shelters": "FloridaShelters.csv",
        "households": "test_households_8.csv",
        "flags": [],
        "expected": "7 of 8 households assigned; HH003 unassigned",
    },
    {
        "id": "TC-02",
        "name": "Household capacity restriction",
        "shelters": "test_shelters_capacity.csv",
        "households": "test_household_capacity.csv",
        "flags": ["--load-weight", "0"],
        "expected": "HH001 assigned intact to Hartner ES",
    },
    {
        "id": "TC-03",
        "name": "Closed shelter exclusion",
        "shelters": "test_shelters_closed.csv",
        "households": "test_household_closed.csv",
        "flags": ["--open-only", "--load-weight", "0"],
        "expected": "HH004 assigned to Miami Edison Senior HS",
    },
    {
        "id": "TC-04",
        "name": "Strict pet accommodation",
        "shelters": "FloridaShelters.csv",
        "households": "test_households_8.csv",
        "flags": ["--no-pet-fallback"],
        "expected": "Pet households assigned only to pet-friendly shelters",
    },
    {
        "id": "TC-05",
        "name": "No suitable shelter",
        "shelters": "test_shelters_no_match.csv",
        "households": "test_household_no_match.csv",
        "flags": ["--no-pet-fallback"],
        "expected": "HH005 remains unassigned",
    },
]


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def is_true(value):
    return str(value).strip().lower() in {
        "1", "true", "yes", "y"
    }


def validate_results(test_id, results, shelters, households):
    """Check algorithm output against expected test conditions."""

    errors = []

    by_id = {
        row["household_id"]: row
        for row in results
    }

    shelter_map = {
        row["ShelterID"]: row
        for row in shelters
    }

    household_map = {
        row["id"]: row
        for row in households
    }

    if len(results) != len(household_map):
        errors.append("Incorrect number of household results")

    if set(by_id) != set(household_map):
        errors.append("Household IDs do not match input")

    # General checks applicable to every test.
    occupancy = {}

    for row in results:
        hid = row["household_id"]

        if hid not in household_map:
            continue

        expected_size = int(household_map[hid]["size"])

        if int(row["size"]) != expected_size:
            errors.append(f"{hid}: household size changed")

        status = row["status"]

        if status not in ("ASSIGNED", "UNASSIGNED"):
            errors.append(f"{hid}: invalid status")
            continue

        if status == "ASSIGNED":
            sid = row["shelter_id"]

            if sid not in shelter_map:
                errors.append(f"{hid}: unknown shelter")
                continue

            occupancy[sid] = (
                occupancy.get(sid, 0) + expected_size
            )

            shelter = shelter_map[sid]
            household = household_map[hid]

            # Special-needs accommodation is mandatory.
            if is_true(household.get("special_needs", "")):
                special = (
                    is_true(shelter.get("SpecialNeeds", ""))
                    or "special needs" in
                    shelter.get("ShelterName", "").lower()
                )

                if not special:
                    errors.append(
                        f"{hid}: special-needs requirement not met"
                    )

    # Scenario-specific checks.

    if test_id == "TC-01":
        assigned = sum(
            r["status"] == "ASSIGNED"
            for r in results
        )

        if assigned != 7:
            errors.append(
                f"Expected 7 assignments, received {assigned}"
            )

        if by_id.get("HH003", {}).get("status") != "UNASSIGNED":
            errors.append("HH003 should remain unassigned")

    elif test_id == "TC-02":
        row = by_id.get("HH001", {})

        if (
            row.get("status") != "ASSIGNED"
            or row.get("shelter_name") != "Hartner ES"
            or row.get("size") != "4"
        ):
            errors.append(
                "HH001 was not assigned intact to Hartner ES"
            )

    elif test_id == "TC-03":
        row = by_id.get("HH004", {})

        if (
            row.get("status") != "ASSIGNED"
            or row.get("shelter_name")
            != "Miami Edison Senior HS"
        ):
            errors.append(
                "HH004 was not assigned to the expected shelter"
            )

        for result in results:
            if result["status"] == "ASSIGNED":
                shelter = shelter_map.get(
                    result["shelter_id"], {}
                )

                if (
                    shelter.get("ShelterStatus", "")
                    .strip().upper() != "OPEN"
                ):
                    errors.append(
                        "A closed or unknown shelter was selected"
                    )

    elif test_id == "TC-04":
        for hid, row in by_id.items():
            if hid not in household_map:
                continue

            household = household_map[hid]

            if (
                is_true(household.get("has_pets", ""))
                and row["status"] == "ASSIGNED"
            ):
                shelter = shelter_map.get(
                    row["shelter_id"], {}
                )

                pet_friendly = (
                    is_true(shelter.get("PetFriendly", ""))
                    or "pet friendly" in
                    shelter.get("ShelterName", "").lower()
                )

                if not pet_friendly:
                    errors.append(
                        f"{hid}: assigned to a non-pet-friendly shelter"
                    )

    elif test_id == "TC-05":
        if by_id.get("HH005", {}).get("status") != "UNASSIGNED":
            errors.append(
                "HH005 should remain unassigned"
            )

    return errors


def run_tests():
    summary = []
    all_assignments = []

    print("\nEMERGENCY SHELTER ALLOCATION - AUTOMATED TESTING")
    print("=" * 65)

    # Temporary directory prevents individual result files
    # from being left in the project folder.
    with tempfile.TemporaryDirectory() as temp_dir:

        for test in TESTS:
            test_id = test["id"]
            test_name = test["name"]

            print(f"\nRunning {test_id}: {test_name}")

            if test["shelters"] == "FloridaShelters.csv":
                shelter_path = DATA_DIR / test["shelters"]
            else:
                shelter_path = TEST_DIR / test["shelters"]

            if test["households"] == "test_households_8.csv":
                household_path = DATA_DIR / test["households"]
            else:
                household_path = TEST_DIR / test["households"]

            algorithm_path = BASE_DIR / "shelter_allocation.py"

            output_path = (
                Path(temp_dir) / f"{test_id}_assignments.csv"
            )

            summary_row = {
                "test_id": test_id,
                "scenario": test_name,
                "expected_result": test["expected"],
                "actual_result": "",
                "status": "NOT RUN",
                "total_households": "",
                "assigned": "",
                "unassigned": "",
                "details": "",
            }

            missing = [
                path.name
                for path in [
                    algorithm_path,
                    shelter_path,
                    household_path,
                ]
                if not path.is_file()
            ]

            if missing:
                summary_row["details"] = (
                    "Missing files: " + ", ".join(missing)
                )
                summary.append(summary_row)
                print("NOT RUN - Missing required files")
                continue

            command = [
                sys.executable,
                str(algorithm_path),
                str(shelter_path),
                "--households",
                str(household_path),
                *test["flags"],
                "--out",
                str(output_path),
            ]

            try:
                process = subprocess.run(
                    command,
                    cwd=BASE_DIR,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )

                if process.returncode != 0:
                    summary_row["status"] = "ERROR"
                    summary_row["details"] = (
                        process.stderr or process.stdout
                    )[-1000:].replace("\n", " ")

                    print("ERROR - Algorithm execution failed")

                elif not output_path.exists():
                    summary_row["status"] = "ERROR"
                    summary_row["details"] = (
                        "Algorithm did not produce an output CSV"
                    )

                    print("ERROR - No output generated")

                else:
                    results = read_csv(output_path)
                    shelters = read_csv(shelter_path)
                    households = read_csv(household_path)

                    errors = validate_results(
                        test_id,
                        results,
                        shelters,
                        households,
                    )

                    assigned = sum(
                        r["status"] == "ASSIGNED"
                        for r in results
                    )

                    unassigned = sum(
                        r["status"] == "UNASSIGNED"
                        for r in results
                    )

                    summary_row["total_households"] = len(results)
                    summary_row["assigned"] = assigned
                    summary_row["unassigned"] = unassigned

                    summary_row["actual_result"] = (
                        f"{assigned} assigned, "
                        f"{unassigned} unassigned"
                    )

                    if errors:
                        summary_row["status"] = "FAIL"
                        summary_row["details"] = "; ".join(errors)
                    else:
                        summary_row["status"] = "PASS"
                        summary_row["details"] = (
                            "All expected conditions satisfied"
                        )

                    # Add results to the unified assignment report.
                    for row in results:
                        all_assignments.append({
                            "test_id": test_id,
                            "scenario": test_name,
                            "household_id": row["household_id"],
                            "household_size": row["size"],
                            "shelter_id": row["shelter_id"],
                            "shelter_name": row["shelter_name"],
                            "distance_km": row["distance_km"],
                            "assignment_status": row["status"],
                            "notes": row["note"],
                        })

                    print(
                        f"{summary_row['status']} - "
                        f"{assigned} assigned, "
                        f"{unassigned} unassigned"
                    )

            except Exception as exc:
                summary_row["status"] = "ERROR"
                summary_row["details"] = (
                    f"{type(exc).__name__}: {exc}"
                )

                print(f"ERROR - {exc}")

            summary.append(summary_row)

    # Output 1: Test summary
    summary_file = TEST_DIR / "test_summary.csv"

    summary_fields = [
        "test_id",
        "scenario",
        "expected_result",
        "actual_result",
        "status",
        "total_households",
        "assigned",
        "unassigned",
        "details",
    ]

    with open(
        summary_file,
        "w",
        newline="",
        encoding="utf-8",
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=summary_fields,
        )
        writer.writeheader()
        writer.writerows(summary)

    # Output 2: All household assignments
    assignments_file = (
        TEST_DIR / "all_household_assignments.csv"
    )

    assignment_fields = [
        "test_id",
        "scenario",
        "household_id",
        "household_size",
        "shelter_id",
        "shelter_name",
        "distance_km",
        "assignment_status",
        "notes",
    ]

    with open(
        assignments_file,
        "w",
        newline="",
        encoding="utf-8",
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=assignment_fields,
        )
        writer.writeheader()
        writer.writerows(all_assignments)

    # Final terminal summary
    passed = sum(r["status"] == "PASS" for r in summary)
    failed = sum(r["status"] == "FAIL" for r in summary)
    errors = sum(r["status"] == "ERROR" for r in summary)
    not_run = sum(r["status"] == "NOT RUN" for r in summary)

    print("\n" + "=" * 65)
    print("FINAL TEST SUMMARY")
    print("=" * 65)

    print(f"Total tests: {len(summary)}")
    print(f"Passed:      {passed}")
    print(f"Failed:      {failed}")
    print(f"Errors:      {errors}")
    print(f"Not run:     {not_run}")

    print("\nGenerated files:")
    print(f"1. {summary_file.name}")
    print(f"2. {assignments_file.name}")


if __name__ == "__main__":
    run_tests()
