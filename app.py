
from flask import Flask, render_template, request
from pathlib import Path
from tempfile import TemporaryDirectory

from shelter_allocation import (
    Household,
    ShelterAllocator,
    load_shelters,
    load_households
)

app = Flask(__name__)

app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

SHELTER_FILE = DATA_DIR / "FloridaShelters.csv"


# Execute the existing shelter allocation algorithm
def run_allocation(households):

    shelters, dropped = load_shelters(
        [str(SHELTER_FILE)],
        open_only=False
    )

    allocator = ShelterAllocator(
        shelters,
        max_distance_km=40,
        load_weight=0.5,
        allow_pet_fallback=False
    )

    allocation = allocator.allocate(households)

    shelter_map = {
        shelter.id: shelter for shelter in shelters
    }

    results = []

    for household in households:

        shelter_id = allocation.assignments.get(household.id)

        if shelter_id is not None:

            shelter = shelter_map[shelter_id]

            results.append({
                "household_id": household.id,
                "size": household.size,
                "shelter_name": shelter.name,
                "county": shelter.county,
                "distance": round(
                    allocation.distances[household.id], 2
                ),
                "status": "Assigned",
                "note": allocation.notes.get(household.id, "")
            })

        else:

            results.append({
                "household_id": household.id,
                "size": household.size,
                "shelter_name": None,
                "county": None,
                "distance": None,
                "status": "Unassigned",
                "note": allocation.unassigned.get(
                    household.id, ""
                )
            })

    return results


# Validate household information before allocation
def validate_households(households):

    if not households:
        raise ValueError("No household requests were provided.")

    ids = set()

    for household in households:

        if not household.id.strip():
            raise ValueError("Household IDs cannot be empty.")

        if household.id in ids:
            raise ValueError("Household IDs must be unique.")

        ids.add(household.id)

        if not 24.3 <= household.lat <= 31.1:
            raise ValueError("Latitude must be within Florida.")

        if not -87.7 <= household.lon <= -79.8:
            raise ValueError("Longitude must be within Florida.")

        if household.size < 1:
            raise ValueError("Household size must be at least 1.")


# Homepage and form processing
@app.route("/", methods=["GET", "POST"])
def index():

    results = []
    error = None
    request_type = "individual"

    if request.method == "POST":

        request_type = request.form.get(
            "request_type", "individual"
        )

        try:


            # Manual household requests
            if request_type == "individual":

                latitudes = request.form.getlist("lat")
                longitudes = request.form.getlist("lon")
                sizes = request.form.getlist("size")
                priorities = request.form.getlist("priority")
                pets = request.form.getlist("has_pets")
                special_needs = request.form.getlist("special_needs")

                households = []

                count = len(latitudes)

                if not all(
                    len(values) == count
                    for values in [
                        longitudes,
                        sizes,
                        priorities,
                        pets,
                        special_needs
                    ]
                ):
                    raise ValueError("Incomplete household information.")

                for i in range(count):

                    household = Household(
                        id=f"HH{i + 1:03d}",
                        lat=float(latitudes[i]),
                        lon=float(longitudes[i]),
                        size=int(sizes[i]),
                        has_pets=pets[i] == "1",
                        special_needs=special_needs[i] == "1",
                        priority=int(priorities[i])
                    )

                    households.append(household)


            # Batch household request
            elif request_type == "batch":

                uploaded_file = request.files.get("household_file")

                if not uploaded_file or not uploaded_file.filename:
                    raise ValueError("Please select a CSV file.")

                if not uploaded_file.filename.lower().endswith(".csv"):
                    raise ValueError("Only CSV files are supported.")

                with TemporaryDirectory() as temp_dir:

                    file_path = Path(temp_dir) / "households.csv"

                    uploaded_file.save(file_path)

                    households = load_households(str(file_path))

            else:
                raise ValueError("Invalid request type.")

            validate_households(households)

            results = run_allocation(households)

        except (ValueError, KeyError, TypeError, OverflowError):
            error = (
                "Invalid household information. Please check "
                "your input values and required CSV columns."
            )

        except OSError:
            error = "Unable to read the required data files."

    total = len(results)

    assigned = sum(
        result["status"] == "Assigned"
        for result in results
    )

    unassigned = total - assigned

    return render_template(
        "index.html",
        results=results,
        total=total,
        assigned=assigned,
        unassigned=unassigned,
        error=error,
        request_type=request_type
    )


if __name__ == "__main__":
    app.run(debug=True)
