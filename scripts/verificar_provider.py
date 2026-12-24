"""Verificador de conformidade de um conector biometrico (BiometricProvider).

Para que serve
--------------
O contrato do conector esta descrito em docs/integracao-biometrica.md. Este script
transforma aquele documento em um COMANDO com resultado aprovado/reprovado, para que o
fornecedor prove conformidade sozinho e a equipe técnica tenha um criterio objetivo de
aceite -- sem depender do autor do sistema, sem banco de dados e sem paciente real.

Uso
---
    # Modo estatico: nao precisa de hardware nem de captura.
    python scripts/verificar_provider.py integracao.leitor:LeitorExemplo

    # Modo completo: exercita o ciclo matricula -> verificacao com capturas reais.
    python scripts/verificar_provider.py integracao.leitor:LeitorExemplo \\
        --amostra "<captura do dedo cadastrado>" \\
        --amostra-errada "<captura de outro dedo>"

Codigo de saida: 0 quando tudo passa, 1 quando ha qualquer reprovacao.
"""

from __future__ import annotations

import argparse
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import MAX_BIOMETRIC_SAMPLE_LENGTH
from app.services.biometric import (
    BiometricProvider,
    BiometricTemplate,
    BiometricVerification,
    probe_biometric_provider,
    resolve_biometric_provider,
)

APROVADO = "PASSOU"
REPROVADO = "FALHOU"
AVISO = "AVISO"
PULADO = "PULADO"


@dataclass(frozen=True)
class Resultado:
    """Resultado de uma verificacao isolada do contrato."""

    situacao: str
    titulo: str
    detalhe: str = ""

    @property
    def reprovado(self) -> bool:
        """Informa se este resultado deve reprovar o conector."""
        return self.situacao == REPROVADO


def _template_de_outro_provider() -> BiometricTemplate:
    """Monta um template do provedor simulado, que o conector real deve recusar."""
    return BiometricTemplate(
        provider="mock-token",
        algorithm="pbkdf2_sha256",
        iterations=120_000,
        salt="c2FsdGVkLXZhbG9y",
        digest="ZGlnZXN0LWRlLW91dHJvLXByb3ZpZGVy",
        enrolled_at="2026-01-01T00:00:00Z",
    )


def _template_corrompido() -> BiometricTemplate:
    """Monta um template com corpo invalido (base64 quebrado)."""
    return BiometricTemplate(
        provider="qualquer",
        algorithm="",
        iterations=-1,
        salt="!!! nao e base64 !!!",
        digest="???",
        enrolled_at="",
    )


def verificar_resolucao(spec: str) -> tuple[Resultado, BiometricProvider | None]:
    """Resolve o conector aplicando a validacao de boot do sistema."""
    try:
        provider = resolve_biometric_provider(spec)
    except RuntimeError as erro:
        return (
            Resultado(REPROVADO, "Resolucao e validacao de boot", str(erro)),
            None,
        )
    return (
        Resultado(
            APROVADO,
            "Resolucao e validacao de boot",
            f"provider_name = '{provider.provider_name}'",
        ),
        provider,
    )


def verificar_recusa_de_template_alheio(provider: BiometricProvider) -> Resultado:
    """`verify` deve recusar template de outro provider sem levantar excecao."""
    titulo = "verify() recusa template de outro provider sem explodir"
    try:
        resultado = provider.verify("qualquer-amostra", _template_de_outro_provider())
    except Exception as erro:  # noqa: BLE001 - o objetivo do teste e provar que nao ocorre
        return Resultado(
            REPROVADO,
            titulo,
            f"levantou {type(erro).__name__}: {erro}. O contrato exige matched=False "
            "(secao 4.4) -- pacientes cadastrados na fase de demonstracao tem template "
            "'mock-token' no banco.",
        )
    if not isinstance(resultado, BiometricVerification):
        return Resultado(REPROVADO, titulo, f"devolveu {type(resultado).__name__}, nao BiometricVerification.")
    if resultado.matched:
        return Resultado(REPROVADO, titulo, "aceitou um template que nao e seu (matched=True).")
    return Resultado(APROVADO, titulo)


def verificar_robustez_do_verify(provider: BiometricProvider) -> list[Resultado]:
    """`verify` nunca pode levantar excecao por entrada malformada."""
    casos = (
        ("amostra vazia", "", _template_de_outro_provider()),
        ("amostra com lixo", "\x00\x01 nao-base64 %%%", _template_de_outro_provider()),
        ("template corrompido", "amostra-qualquer", _template_corrompido()),
    )
    resultados: list[Resultado] = []
    for descricao, amostra, template in casos:
        titulo = f"verify() e robusto: {descricao}"
        try:
            resultado = provider.verify(amostra, template)
        except Exception as erro:  # noqa: BLE001 - o objetivo do teste e provar que nao ocorre
            resultados.append(
                Resultado(REPROVADO, titulo, f"levantou {type(erro).__name__}: {erro}")
            )
            continue
        if not isinstance(resultado, BiometricVerification):
            resultados.append(
                Resultado(REPROVADO, titulo, f"devolveu {type(resultado).__name__}.")
            )
        elif resultado.matched:
            resultados.append(Resultado(REPROVADO, titulo, "aceitou entrada invalida."))
        else:
            resultados.append(Resultado(APROVADO, titulo))
    return resultados


def verificar_erro_de_enroll(provider: BiometricProvider) -> Resultado:
    """`enroll` deve levantar ValueError com mensagem legivel para amostra invalida."""
    titulo = "enroll() falha com ValueError e mensagem em portugues"
    try:
        provider.enroll("")
    except ValueError as erro:
        mensagem = str(erro).strip()
        if not mensagem:
            return Resultado(REPROVADO, titulo, "ValueError sem mensagem -- a recepcao veria a tela em branco.")
        return Resultado(APROVADO, titulo, f"mensagem: '{mensagem}'")
    except Exception as erro:  # noqa: BLE001 - qualquer outro tipo reprova
        return Resultado(
            REPROVADO,
            titulo,
            f"levantou {type(erro).__name__} em vez de ValueError. O sistema converte "
            "ValueError em HTTP 400 com a mensagem exibida ao operador (secao 4.4).",
        )
    return Resultado(
        AVISO,
        titulo,
        "amostra vazia foi aceita sem erro. Confirme que o seu enroll rejeita capturas "
        "invalidas -- o sistema ja barra amostra vazia antes, entao isto pode ser aceitavel.",
    )


def verificar_concorrencia(provider: BiometricProvider, *, threads: int = 8) -> Resultado:
    """`verify` chamado de varias threads nao pode corromper estado nem explodir.

    Oito threads espelham o paralelismo real do Waitress em producao.
    """
    titulo = f"verify() suporta {threads} chamadas simultaneas"
    falhas: list[str] = []
    barreira = threading.Barrier(threads)

    def _tarefa() -> None:
        try:
            barreira.wait(timeout=10)
            provider.verify("amostra-concorrente", _template_de_outro_provider())
        except Exception as erro:  # noqa: BLE001 - coletamos para reportar
            falhas.append(f"{type(erro).__name__}: {erro}")

    trabalhadores = [threading.Thread(target=_tarefa) for _ in range(threads)]
    for t in trabalhadores:
        t.start()
    for t in trabalhadores:
        t.join(timeout=30)
    if any(t.is_alive() for t in trabalhadores):
        return Resultado(REPROVADO, titulo, "alguma thread travou -- provavel deadlock no acesso ao dispositivo.")
    if falhas:
        return Resultado(REPROVADO, titulo, "; ".join(sorted(set(falhas))[:3]))
    return Resultado(APROVADO, titulo)


def verificar_sonda(provider: BiometricProvider) -> Resultado:
    """Reporta se o conector implementa o `self_test()` opcional."""
    titulo = "self_test() opcional para a sonda /readyz"
    estado, detalhe = probe_biometric_provider(provider)
    if estado == "nao-suportado":
        return Resultado(
            AVISO,
            titulo,
            "nao implementado. Sem ele, /readyz nao consegue reportar leitor fora do ar "
            "e a equipe so descobre pelo balcao. Recomendado, nao obrigatorio.",
        )
    if estado == "ok":
        return Resultado(APROVADO, titulo, "leitor respondeu a sondagem.")
    return Resultado(AVISO, titulo, f"leitor sondado como indisponivel: {detalhe}")


def _matricular(provider: BiometricProvider, amostra: str) -> tuple[Resultado, BiometricTemplate | None]:
    """Executa `enroll` e confere o tipo e os campos do template devolvido."""
    titulo = "enroll() devolve BiometricTemplate valido"
    try:
        template = provider.enroll(amostra)
    except Exception as erro:  # noqa: BLE001 - reprova com o tipo original
        return (Resultado(REPROVADO, titulo, f"{type(erro).__name__}: {erro}"), None)
    if not isinstance(template, BiometricTemplate):
        return (Resultado(REPROVADO, titulo, f"devolveu {type(template).__name__}."), None)
    if not isinstance(template.iterations, int):
        detalhe = "campo 'iterations' precisa ser int (vai para JSON)."
        return (Resultado(REPROVADO, titulo, detalhe), None)
    return (Resultado(APROVADO, titulo, f"algorithm='{template.algorithm}'"), template)


def _round_trip(template: BiometricTemplate) -> tuple[Resultado, BiometricTemplate | None]:
    """Confere que o template sobrevive a serializacao JSON, como o banco exige."""
    titulo = "Template sobrevive a ida e volta por JSON"
    try:
        reconstruido = BiometricTemplate.from_json(template.to_json())
    except Exception as erro:  # noqa: BLE001 - reprova com o tipo original
        return (Resultado(REPROVADO, titulo, f"{type(erro).__name__}: {erro}"), None)
    return (Resultado(APROVADO, titulo), reconstruido)


def _conferir_amostra(
    provider: BiometricProvider,
    template: BiometricTemplate,
    amostra: str,
    *,
    titulo: str,
    esperado: bool,
) -> Resultado:
    """Roda `verify` e compara com a decisao esperada."""
    try:
        resultado = provider.verify(amostra, template)
    except Exception as erro:  # noqa: BLE001 - reprova com o tipo original
        return Resultado(REPROVADO, titulo, f"{type(erro).__name__}: {erro}")
    if resultado.matched == esperado:
        return Resultado(APROVADO, titulo, f"score={resultado.score}" if esperado else "")
    if esperado:
        return Resultado(REPROVADO, titulo, "recusou a propria amostra apos serializacao.")
    return Resultado(REPROVADO, titulo, "aceitou a amostra errada (falso positivo).")


def verificar_ciclo_completo(
    provider: BiometricProvider, amostra: str, amostra_errada: str
) -> list[Resultado]:
    """Exercita matricula -> serializacao -> verificacao com capturas reais."""
    resultado_enroll, template = _matricular(provider, amostra)
    resultados = [resultado_enroll]
    if template is None:
        return resultados

    resultado_json, reconstruido = _round_trip(template)
    resultados.append(resultado_json)
    if reconstruido is None:
        return resultados

    resultados.append(
        _conferir_amostra(
            provider,
            reconstruido,
            amostra,
            titulo="verify() aceita a amostra correta apos a ida e volta",
            esperado=True,
        )
    )

    titulo_nok = "verify() recusa a amostra errada"
    if not amostra_errada:
        resultados.append(Resultado(PULADO, titulo_nok, "informe --amostra-errada"))
        return resultados
    resultados.append(
        _conferir_amostra(
            provider, reconstruido, amostra_errada, titulo=titulo_nok, esperado=False
        )
    )
    return resultados


def verificar_limite_de_amostra(amostra: str) -> Resultado:
    """Confere que a captura cabe no limite que o sistema aceita."""
    titulo = f"Amostra cabe no limite de {MAX_BIOMETRIC_SAMPLE_LENGTH} caracteres"
    if not amostra:
        return Resultado(PULADO, titulo, "nenhuma amostra informada")
    if len(amostra) > MAX_BIOMETRIC_SAMPLE_LENGTH:
        return Resultado(
            REPROVADO,
            titulo,
            f"a amostra tem {len(amostra)} caracteres. O sistema recusa antes de chegar ao "
            "conector -- envie uma referencia compacta de captura (secao 4.3).",
        )
    return Resultado(APROVADO, titulo, f"{len(amostra)} caracteres")


def executar(spec: str, *, amostra: str, amostra_errada: str) -> list[Resultado]:
    """Roda a bateria completa e devolve os resultados na ordem de execucao."""
    resultado_resolucao, provider = verificar_resolucao(spec)
    if provider is None:
        return [resultado_resolucao]

    resultados = [resultado_resolucao]
    resultados.append(verificar_recusa_de_template_alheio(provider))
    resultados.extend(verificar_robustez_do_verify(provider))
    resultados.append(verificar_erro_de_enroll(provider))
    resultados.append(verificar_concorrencia(provider))
    resultados.append(verificar_sonda(provider))
    resultados.append(verificar_limite_de_amostra(amostra))
    if amostra:
        resultados.extend(verificar_ciclo_completo(provider, amostra, amostra_errada))
    else:
        resultados.append(
            Resultado(
                PULADO,
                "Ciclo completo matricula -> verificacao",
                "rode de novo com --amostra para exercitar o hardware real",
            )
        )
    return resultados


def _imprimir(resultados: list[Resultado]) -> None:
    """Imprime o relatorio legivel."""
    largura = max(len(r.titulo) for r in resultados) + 2
    print()
    for r in resultados:
        print(f"  [{r.situacao:^7}] {r.titulo.ljust(largura)}", end="")
        print(f" {r.detalhe}" if r.detalhe else "")
    reprovados = [r for r in resultados if r.reprovado]
    avisos = [r for r in resultados if r.situacao == AVISO]
    print()
    print(f"  {len(resultados)} verificacoes | {len(reprovados)} reprovadas | {len(avisos)} avisos")
    print()
    if reprovados:
        print("  CONECTOR REPROVADO. Corrija os itens acima antes da homologacao.")
        print("  O contrato completo esta em docs/integracao-biometrica.md.")
    else:
        print("  CONECTOR APROVADO nas verificacoes automatizadas.")
        print("  Faltam os itens que exigem hardware e medicao: FAR/FRR e o fluxo ponta a")
        print("  ponta pela interface web (docs/integracao-biometrica.md, secao 7).")
    print()


def main() -> int:
    """Ponto de entrada do verificador."""
    parser = argparse.ArgumentParser(
        description="Verifica se um conector cumpre o contrato BiometricProvider.",
        epilog="Contrato completo: docs/integracao-biometrica.md",
    )
    parser.add_argument("spec", help="Conector no formato 'modulo:Classe'.")
    parser.add_argument(
        "--amostra",
        default="",
        help="Captura real de um dedo. Habilita o ciclo matricula -> verificacao.",
    )
    parser.add_argument(
        "--amostra-errada",
        default="",
        help="Captura de OUTRO dedo, para provar que o conector recusa falso positivo.",
    )
    argumentos = parser.parse_args()

    print(f"\nVerificando conector: {argumentos.spec}")
    resultados = executar(
        argumentos.spec,
        amostra=argumentos.amostra,
        amostra_errada=argumentos.amostra_errada,
    )
    _imprimir(resultados)
    return 1 if any(r.reprovado for r in resultados) else 0


if __name__ == "__main__":
    raise SystemExit(main())
