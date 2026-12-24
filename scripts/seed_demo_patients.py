from __future__ import annotations

import os
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import APP_ENV
from app.services.patient_service import PatientService
from scripts.seed_common import ensure_demo_seed_allowed


DEMO_PATIENT_NAMES = (
    "Ana Paula Ribeiro",
    "Bruno Henrique Alves",
    "Carla Mendes Rocha",
    "Diego Rafael Nunes",
    "Elisa Martins Costa",
    "Fabio Augusto Lima",
    "Gabriela Torres Silva",
    "Hugo Fernando Batista",
    "Isabela Araujo Gomes",
    "Joao Pedro Carvalho",
    "Karina Lopes Ferreira",
    "Lucas Mateus Barbosa",
    "Mariana Cristina Souza",
    "Nelson Duarte Campos",
    "Olivia Moreira Reis",
    "Paulo Roberto Cardoso",
    "Quiteria Santos Melo",
    "Renata Vieira Pires",
    "Samuel Teixeira Ramos",
    "Tatiane Freitas Moura",
    "Ulisses Andrade Pinto",
    "Vanessa Brito Cunha",
    "Wagner Soares Dias",
    "Xenia Castro Farias",
    "Yasmin Helena Matos",
    "Zelia Monteiro Franco",
    "Aline Beatriz Oliveira",
    "Caio Eduardo Martins",
    "Daniela Cristina Fonseca",
    "Eduardo Felipe Assis",
    "Fernanda Tavares Maia",
    "Gustavo Henrique Neves",
    "Helena Batista Correia",
    "Igor Luiz Peixoto",
    "Juliana Rocha Amaral",
    "Leandro Borges Vieira",
    "Monica Sales Pereira",
    "Natalia Campos Leite",
    "Otavio Reis Teodoro",
    "Patricia Lima Duarte",
)

LOCATIONS = (
    ("Cidade Exemplo A", "Bairro Norte", "UF"),
    ("Cidade Exemplo B", "Bairro Sul", "UF"),
    ("Cidade Exemplo C", "Bairro Oeste", "UF"),
    ("Cidade Exemplo D", "Bairro Leste", "UF"),
)

DOCTORS = (
    "Dra. Helena Duarte",
    "Dr. Marcos Lima",
    "Dra. Renata Campos",
    "Dr. Paulo Azevedo",
    "Dra. Camila Torres",
)

PROCEDURE_CODES = (
    "03.04.01.036-7",
    "03.04.01.037-5",
    "03.04.01.039-1",
    "03.04.01.040-5",
    "03.04.01.041-3",
    "03.04.01.045-6",
    "03.04.01.050-2",
    "03.04.01.053-7",
)

MARITAL_STATUSES = ("Solteiro", "Casado", "Divorciado", "Viuvo")


def _demo_patient_payload(index: int, full_name: str) -> dict[str, str | tuple[str, ...]]:
    city, district, state = LOCATIONS[(index - 1) % len(LOCATIONS)]
    procedure_code = PROCEDURE_CODES[(index - 1) % len(PROCEDURE_CODES)]
    birth_day = ((index * 3) % 27) + 1
    birth_month = ((index + 4) % 12) + 1
    birth_year = 1958 + ((index * 7) % 45)
    appointment_day = ((index + 14) % 28) + 1
    appointment_hour = 7 + (index % 9)
    sex = "Feminino" if index % 2 else "Masculino"

    return {
        "full_name": full_name,
        "document_id": f"CPF-DEMO-{index:06d}",
        "medical_record": f"PRONT-DEMO-{index:06d}",
        "attendance": f"ATD-DEMO-{index:06d}",
        "city": city,
        "district": district,
        "state": state,
        "doctor": DOCTORS[(index - 1) % len(DOCTORS)],
        "bed": f"Ambulatorio {((index - 1) % 12) + 1:02d}",
        "appointment_datetime": f"{appointment_day:02d}/05/2026 {appointment_hour:02d}:30",
        "same_registration": f"SAME-DEMO-{index:06d}",
        "cns": f"CNS-DEMO-{index:06d}",
        "sex": sex,
        "marital_status": MARITAL_STATUSES[(index - 1) % len(MARITAL_STATUSES)],
        "apac_number": f"APAC-DEMO-{index:06d}",
        "apac_validity": "31/12/2026",
        "birth_date": f"{birth_day:02d}/{birth_month:02d}/{birth_year}",
        "phone": f"(00) 9{index:04d}-{(index * 37) % 10000:04d}",
        "notes": "Paciente ficticio para demonstracao. Nao usar como dado real.",
        "biometric_sample": f"bio-demo-{index:06d}",
        "photo_data": "",
        "procedure_codes": (procedure_code,),
    }


def seed_demo_patients() -> tuple[int, int]:
    # O guard vem ANTES de qualquer serviço: nada toca o banco se ele recusar.
    ensure_demo_seed_allowed(
        app_env=APP_ENV,
        allow_flag=os.getenv("APP_ALLOW_DEMO_SEED", ""),
    )
    service = PatientService(initialize_runtime=True)
    created = 0
    skipped = 0

    for index, full_name in enumerate(DEMO_PATIENT_NAMES, start=1):
        try:
            service.create_patient(**_demo_patient_payload(index, full_name))
            created += 1
        except ValueError as error:
            if "paciente cadastrado" not in str(error):
                raise
            skipped += 1

    return created, skipped


if __name__ == "__main__":
    created_count, skipped_count = seed_demo_patients()
    print(f"Pacientes demo: {created_count} criados, {skipped_count} ja existiam.")
