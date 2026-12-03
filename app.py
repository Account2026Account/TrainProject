from datetime import date, timedelta
from flask import Flask, render_template, jsonify

app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/plate/<int:number>")
def plate(number):
    """Электронный паспорт плиты по разделу 2.4 (демо-данные)."""
    made = date(2026, 9, 19) + timedelta(days=number % 60)
    return jsonify({
        "Идентификатор": f"НГП-{number:06d}",
        "Производитель": "Завод в Великом Новгороде",
        "Дата изготовления": made.strftime("%d.%m.%Y"),
        "Тип": "Плита НГП 4.0, ≈ 5330 × 2500 × 200 мм",
        "Материал": "Предварительно напряжённый железобетон",
        "Место установки (условно)": f"км {number * 5.33 / 1000:.3f}",
        "История": "Назначен осмотр" if number % 17 == 0 else "Замечаний нет",
    })


if __name__ == "__main__":
    app.run(debug=True)