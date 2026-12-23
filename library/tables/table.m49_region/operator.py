"""Replace three-digit UN M49 region codes in one CSV column with English names."""

import csv
import io


def run(inputs, params) -> dict:
    # UN Statistics Division, https://unstats.un.org/unsd/methodology/m49/overview/
    # Distinct nonempty Region Code and Region Name pairs, ordered by code.
    with open("m49-regions.csv", encoding="utf-8", newline="") as stream:
        regions = {item["code"]: item["region"] for item in csv.DictReader(stream)}
    rows = csv.reader(io.StringIO(inputs["csv"].removeprefix("\ufeff"), newline=""), strict=True)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    try:
        header = next(rows, [])
        names = [field.strip() for field in header]
        if not names or not all(names) or len(set(names)) != len(names):
            raise ValueError("CSV requires non-empty, unique column names")
        column = params["column"].strip()
        if column not in names:
            raise ValueError("Select an M49 region column from the CSV header")
        position = names.index(column)
        writer.writerow(header)
        for row in rows:
            if row:
                if len(row) != len(header):
                    raise ValueError(f"CSV line {rows.line_num}: unexpected number of fields")
                code = row[position].strip()
                if code not in regions:
                    raise ValueError(f"CSV line {rows.line_num}: expected a three-digit M49 region code")
                row[position] = regions[code]
            writer.writerow(row)
    except csv.Error as exc:
        raise ValueError(f"CSV line {rows.line_num}: {exc}") from exc
    return {"csv": output.getvalue()}
