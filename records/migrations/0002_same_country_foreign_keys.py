"""Composite foreign keys: a record's district and program must be in its country.

Django cannot express multi-column foreign keys, so they are added with SQL.
They target the UNIQUE (id, country_id) constraints from
countries.0003_district_program_id_country_key.

PostgreSQL only. On other databases (SQLite for quick local runs) this is a
no-op and OperationalRecord.save() remains the guard.
"""

from django.db import migrations

CONSTRAINTS = [
    ("record_district_same_country_fk", "district_id", "countries_district"),
    ("record_program_same_country_fk", "program_id", "countries_program"),
]


def add_constraints(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for name, column, table in CONSTRAINTS:
        schema_editor.execute(
            f"ALTER TABLE records_operationalrecord ADD CONSTRAINT {name} "
            f"FOREIGN KEY ({column}, country_id) REFERENCES {table} (id, country_id) "
            "DEFERRABLE INITIALLY DEFERRED"
        )


def drop_constraints(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for name, _column, _table in CONSTRAINTS:
        schema_editor.execute(f"ALTER TABLE records_operationalrecord DROP CONSTRAINT {name}")


class Migration(migrations.Migration):
    dependencies = [
        ("records", "0001_initial"),
        ("countries", "0003_district_program_id_country_key"),
    ]

    operations = [migrations.RunPython(add_constraints, drop_constraints)]
