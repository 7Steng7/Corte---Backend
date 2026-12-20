from datetime import date, datetime

import pytest

from app.modules.sources import dataset
from app.modules.sources.reader import FileProblem
from tests.files import HEADER, NOVEMBER, OCTOBER, csv_file, excel_file

TODAY = date(2026, 12, 20)


@pytest.fixture
def prepare(tmp_path):
    def run(content: bytes, kind="csv", known=()):
        path = tmp_path / "file"
        path.write_bytes(content)
        return dataset.prepare(path, kind, known)

    return run


def test_reads_a_csv_as_excel_exports_it_in_spanish(prepare):
    read = prepare(csv_file(*NOVEMBER).decode().encode("cp1252"))
    assert read.detail == "CSV · separado por punto y coma"
    assert [(c.name, c.type, c.usage) for c in read.columns] == [
        ("id_pedido", "text", "id"),
        ("fecha", "date", "period_date"),
        ("region", "text", "dimension"),
        ("dias", "number", "measure"),
        ("a_tiempo", "boolean", "measure"),
        ("estado", "text", "dimension"),
    ]
    assert read.columns[3].sample == "3,5"


def test_reads_excel_with_native_values(prepare):
    content = excel_file(["P1", datetime(2026, 11, 3), "Caribe", 3.5, True, "Entregado"])
    read = prepare(content, "excel")
    assert read.detail == "Excel · hoja Pedidos"
    assert [c.type for c in read.columns] == ["text", "date", "text", "number", "boolean", "text"]


def test_joins_months_and_the_last_version_of_a_row_wins(prepare):
    november = prepare(csv_file(*NOVEMBER, NOVEMBER[0]))
    corrected = ["P1", "03/11/2026", "Caribe", "9", "No", "Devuelto"]
    october = prepare(csv_file(*OCTOBER, corrected), known=november.columns)
    uploads = [november.parquet, october.parquet]

    summary = dataset.summarize(november.columns, uploads, TODAY)

    assert summary.periods == ["2026-11", "2026-10"]
    assert (summary.quality.read, summary.quality.duplicates, summary.rows) == (8, 2, 6)
    with dataset.opened(november.columns, uploads) as connection:
        assert connection.execute("SELECT c3 FROM data WHERE c0 = 'P1'").fetchall() == [(9.0,)]


def test_the_same_product_in_two_warehouses_is_not_a_duplicate(prepare):
    header = ["sku", "fecha", "bodega"]
    rows = [["HR-50", "30/11/2026", "Cali"], ["HR-50", "30/11/2026", "Bogotá"]]
    read = prepare(csv_file(*rows, header=header))
    assert dataset.summarize(read.columns, [read.parquet], TODAY).quality.duplicates == 0


def test_counts_rows_without_a_usable_date_or_dimension(prepare):
    read = prepare(
        csv_file(
            *NOVEMBER,
            ["P5", "", "Caribe", "1", "Sí", "Entregado"],
            ["P6", "01/11/2062", "Caribe", "1", "Sí", "Entregado"],
            ["P7", "07/11/2026", "", "1", "Sí", "Entregado"],
        )
    )
    summary = dataset.summarize(read.columns, [read.parquet], TODAY)
    assert (summary.quality.out_of_period, summary.quality.missing_dimension) == (2, 1)
    assert summary.periods == ["2026-11"]


def test_a_new_month_may_write_decimals_in_another_way_and_reorder_columns(prepare):
    first = prepare(csv_file(*NOVEMBER))
    order = [3, 0, 1, 2, 5, 4]
    row = ["P10", "01/12/2026", "Caribe", "2.75", "Sí", "Entregado"]
    second = prepare(
        csv_file([row[i] for i in order], header=[HEADER[i] for i in order]), known=first.columns
    )
    with dataset.opened(first.columns, [second.parquet]) as connection:
        assert connection.execute("SELECT c0, c3 FROM data").fetchall() == [("P10", 2.75)]


def test_says_where_a_value_does_not_fit(prepare):
    first = prepare(csv_file(*NOVEMBER))
    bad = csv_file(NOVEMBER[0], ["P11", "02/12/2026", "Caribe", "tres", "Sí", "Entregado"])
    with pytest.raises(
        FileProblem, match="«dias» trae «tres» en la fila 3 y se esperaba un número"
    ):
        prepare(bad, known=first.columns)


@pytest.mark.parametrize(
    ("content", "kind", "message"),
    [
        (b"", "csv", "vacío"),
        (b"a;b\n", "csv", "solo tiene el encabezado"),
        (b"a;a\n1;2", "csv", "más de una columna llamada «a»"),
        (b"a;b\n1;2;3", "csv", "La fila 2 tiene más valores"),
        (b"\x00\x01", "csv", "no es un CSV"),
        (b"not a zip", "excel", "No se pudo abrir"),
    ],
)
def test_explains_files_it_cannot_use(prepare, content, kind, message):
    with pytest.raises(FileProblem, match=message):
        prepare(content, kind)


def test_text_cannot_reach_files_or_change_the_query(prepare):
    header = ["id", 'x" DROP TABLE data --']
    read = prepare(csv_file(["1", "' OR 1=1 --"], header=header))
    with dataset.opened(read.columns, [read.parquet]) as connection:
        assert connection.execute("SELECT c1 FROM data").fetchall() == [("' OR 1=1 --",)]
        with pytest.raises(Exception, match="disabled"):
            connection.execute("SELECT * FROM read_csv('pyproject.toml')")
