# Florida Emergency Shelter Allocation System

## Project Overview

The Florida Emergency Shelter Allocation System is designed to assist with the allocation of households to emergency shelters based on their geographic location, household size, shelter capacity, and accommodation requirements.

The system uses a Python-based allocation algorithm that evaluates available shelter options and prioritizes households based on their needs and allocation constraints. A web-based dashboard provides an interface for submitting household information and visualizing allocation results.

This project was developed as part of an academic capstone project.

## Features

- Geographic distance-based shelter allocation.
- Shelter capacity management.
- Household prioritization.
- Pet-friendly shelter matching.
- Special needs accommodation matching.
- Household allocation without splitting family members.
- Manual submission of one or multiple households.
- Batch allocation through CSV file uploads.
- Allocation results displaying assigned shelters, distances, statuses, and additional notes.
- Automated algorithm testing and consolidated test reports.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Shelter allocation algorithm |
| Flask | Web application and backend integration |
| HTML | Dashboard structure |
| CSS | Dashboard styling |
| JavaScript | Dynamic interface functionality |
| Jinja2 | Server-side template rendering |
| CSV | Shelter datasets, household inputs, and test results |
| Power BI | Data preparation and transformation |

## Data Sources

The shelter dataset was consolidated using publicly available emergency shelter information from:

- FEMA National Shelter System
- Miami-Dade County
- Hillsborough County
- Manatee County

The datasets were cleaned, standardized, and combined into a unified CSV file to support the allocation algorithm.

## Project Structure

```text
shelter-allocation/
├── app.py
├── shelter_allocation.py
├── requirements.txt
├── README.md
├── .gitignore
├── data/
│   ├── FloridaShelters.csv
│   └── test_households_8.csv
├── templates/
│   └── index.html
├── static/
│   └── style.css
└── tests/
    ├── run_all_tests.py
    ├── test_shelters_capacity.csv
    ├── test_household_capacity.csv
    ├── test_shelters_closed.csv
    ├── test_household_closed.csv
    ├── test_shelters_no_match.csv
    └── test_household_no_match.csv
```

## Installation and Setup

### 1. Clone the repository

Clone the repository and navigate to the project directory.

### 2. Create a virtual environment

```bash
python -m venv .venv
```

### 3. Activate the virtual environment

Windows:

```powershell
.venv\Scripts\activate
```

macOS/Linux:

```bash
source .venv/bin/activate
```

### 4. Install dependencies

```bash
pip install -r requirements.txt
```

## Running the Application

From the root directory, run:

```bash
python app.py
```

Open the following address in a web browser:

http://127.0.0.1:5000

The dashboard supports two allocation methods:

- **Manual Request:** Enter household information directly into the interface.
- **Batch Allocation:** Upload a CSV file containing multiple household requests.

A sample household dataset is provided in `data/test_households_8.csv`.

### CSV Input Format

| Field | Description | Required |
|---|---|---|
| id | Unique household identifier | Yes |
| lat | Household latitude | Yes |
| lon | Household longitude | Yes |
| size | Number of household members | Yes |
| has_pets | Pet accommodation requirement | No |
| special_needs | Special needs accommodation requirement | No |
| priority | Household priority level | No |

## Testing and Evaluation

The project includes an automated testing script that evaluates the allocation algorithm across five established test scenarios.

| Test ID | Test Scenario |
|---|---|
| TC-01 | Baseline allocation |
| TC-02 | Household capacity restriction |
| TC-03 | Closed shelter exclusion |
| TC-04 | Strict pet accommodation |
| TC-05 | No suitable shelter |

Additional validation checks are performed to verify household integrity, assignment validity, and accommodation requirements.

To execute the automated tests, run the following command from the root directory:

```bash
python tests/run_all_tests.py
```

The testing script generates two consolidated reports inside the `tests/` directory:

- `test_summary.csv`: Expected results, actual results, and test execution statuses.
- `all_household_assignments.csv`: Detailed household allocation results across all test scenarios.

## Limitations

- The system relies on previously collected shelter data and does not verify shelter availability in real time.
- Geographic distances are calculated using coordinates rather than actual road routes or travel times.
- Shelter assignments are recommendations and do not represent confirmed reservations.
- Shelter occupancy is managed within each allocation execution and is not persisted between independent requests.

The system is intended as an academic planning prototype and is not designed to replace official emergency management services.