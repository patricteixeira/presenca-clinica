from argparse import ArgumentParser
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> None:
    """Valida argumentos de CLI antes de iniciar o servidor."""
    parser = ArgumentParser(description="Inicia o servidor web Presença Clínica.")
    parser.parse_args(argv)

    from app.web import run_from_environment

    run_from_environment()


if __name__ == "__main__":
    main()
