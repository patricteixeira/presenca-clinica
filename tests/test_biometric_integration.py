"""Testes do ponto de extensão do leitor biométrico real.

Estes testes protegem o que um integrador precisa fazer: plugar um
conector de terceiro por configuração e conseguir descobrir sozinho se ele cumpre o
contrato. Cobrem quatro garantias:

1. A validação de boot recusa conectores que não cumprem o contrato **antes** de subir,
   com mensagem que diz o que está errado (e não um AttributeError no meio de um
   cadastro de paciente).
2. Falha de hardware do leitor é distinguível de digital não reconhecida.
3. A sonda de prontidão informa o estado do leitor.
4. O verificador de conformidade (`scripts/verificar_provider.py`) aprova um conector
   correto e reprova cada violação isolada do contrato.
"""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from app.services.attendance_service import AttendanceService
from app.services.biometric import (
    BiometricDeviceUnavailableError,
    BiometricTemplate,
    BiometricVerification,
    MockBiometricProvider,
    probe_biometric_provider,
    resolve_biometric_provider,
)
from app.config import MAX_BIOMETRIC_SAMPLE_LENGTH
from app.services.patient_service import PatientService
from scripts import verificar_provider
from tests.postgres_helpers import drop_test_schema, require_postgres_url


# ---------------------------------------------------------------------------
# Conectores de mentira usados como alvo dos testes. Cada um viola exatamente uma
# cláusula do contrato, para que a mensagem de erro possa ser verificada isoladamente.
# ---------------------------------------------------------------------------


def _template(provider: str = "conector-fake") -> BiometricTemplate:
    """Monta um template mínimo válido para os testes."""
    return BiometricTemplate(
        provider=provider,
        algorithm="ansi-378",
        iterations=0,
        salt="",
        digest="ZGlnaXRhbA==",
        enrolled_at="2026-07-30T12:00:00Z",
    )


class ConectorConforme:
    """Conector de referência: cumpre o contrato inteiro."""

    provider_name = "conector-fake"

    def enroll(self, sample: str) -> BiometricTemplate:
        """Matricula a amostra."""
        if not sample.strip():
            raise ValueError("Não foi possível ler a digital. Capture novamente.")
        return _template()

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Verifica a amostra contra o template."""
        if template.provider != self.provider_name:
            return BiometricVerification(matched=False, score=0.0, provider=self.provider_name)
        return BiometricVerification(
            matched=bool(sample.strip()), score=0.9, provider=self.provider_name
        )

    def self_test(self) -> bool:
        """Informa que o leitor responde."""
        return True


class ConectorComConstrutorExigente:
    """Viola a cláusula do construtor sem argumentos."""

    provider_name = "exigente"

    def __init__(self, porta: str) -> None:
        """Exige argumento — o sistema não tem como fornecer."""
        self.porta = porta

    def enroll(self, sample: str) -> BiometricTemplate:
        """Irrelevante para o teste."""
        return _template()

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Irrelevante para o teste."""
        return BiometricVerification(matched=True, score=1.0, provider=self.provider_name)


class ConectorComAssinaturaErrada:
    """Viola a assinatura de `enroll` — exige um parâmetro que o sistema nunca passa."""

    provider_name = "assinatura-errada"

    def enroll(self, sample: str, limiar: float) -> BiometricTemplate:
        """Assinatura incompatível com a chamada do sistema."""
        return _template()

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Irrelevante para o teste."""
        return BiometricVerification(matched=True, score=1.0, provider=self.provider_name)


class ConectorSemNome:
    """Viola a cláusula de `provider_name` não vazio."""

    provider_name = "   "

    def enroll(self, sample: str) -> BiometricTemplate:
        """Irrelevante para o teste."""
        return _template()

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Irrelevante para o teste."""
        return BiometricVerification(matched=True, score=1.0, provider="")


class ConectorComLeitorMorto:
    """Sinaliza indisponibilidade de hardware em vez de fingir que a digital não bateu."""

    provider_name = "leitor-morto"

    def enroll(self, sample: str) -> BiometricTemplate:
        """Falha de captura por hardware."""
        raise ValueError("Leitor não responde.")

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Recusa sem levantar exceção, mas marca o leitor como indisponível."""
        return BiometricVerification(
            matched=False, score=0.0, provider=self.provider_name, device_available=False
        )

    def self_test(self) -> bool:
        """Informa que o leitor não responde."""
        return False


class ConectorQueExplodeNoSelfTest:
    """`self_test` levanta exceção — a sonda não pode derrubar a aplicação por isso."""

    provider_name = "self-test-quebrado"

    def enroll(self, sample: str) -> BiometricTemplate:
        """Irrelevante para o teste."""
        return _template()

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Irrelevante para o teste."""
        return BiometricVerification(matched=True, score=1.0, provider=self.provider_name)

    def self_test(self) -> bool:
        """Simula SDK que estoura em vez de devolver booleano."""
        raise OSError("device handle inválido")


class ValidacaoDeBootDoProviderTests(unittest.TestCase):
    """A recusa precisa acontecer no boot, com mensagem acionável pelo fornecedor."""

    def test_conector_conforme_e_aceito(self) -> None:
        """Valida que o conector de referência passa por toda a validação de boot."""
        provider = resolve_biometric_provider(
            "tests.test_biometric_integration:ConectorConforme"
        )
        self.assertEqual(provider.provider_name, "conector-fake")

    def test_construtor_com_argumento_obrigatorio_e_recusado(self) -> None:
        """Valida que construtor exigente falha no boot, não na instanciação silenciosa."""
        with self.assertRaisesRegex(RuntimeError, "construtor"):
            resolve_biometric_provider(
                "tests.test_biometric_integration:ConectorComConstrutorExigente"
            )

    def test_assinatura_incompativel_de_enroll_e_recusada(self) -> None:
        """Valida que `enroll` com parâmetro extra é recusado antes de subir.

        Este é o caso que a validação por `hasattr` deixava passar: o conector tinha o
        atributo, então o boot aprovava, e a falha só aparecia no cadastro do primeiro
        paciente.
        """
        with self.assertRaisesRegex(RuntimeError, "enroll"):
            resolve_biometric_provider(
                "tests.test_biometric_integration:ConectorComAssinaturaErrada"
            )

    def test_provider_name_vazio_e_recusado(self) -> None:
        """Valida que `provider_name` em branco é recusado — ele identifica o template."""
        with self.assertRaisesRegex(RuntimeError, "provider_name"):
            resolve_biometric_provider("tests.test_biometric_integration:ConectorSemNome")


class SinalizacaoDeLeitorIndisponivelTests(unittest.TestCase):
    """Falha de hardware não pode se confundir com digital não reconhecida."""

    def test_verificacao_tem_dispositivo_disponivel_por_padrao(self) -> None:
        """Valida retrocompatibilidade: conector que ignora o campo segue funcionando."""
        verificacao = BiometricVerification(matched=False, score=0.0, provider="qualquer")
        self.assertTrue(verificacao.device_available)

    def test_conector_pode_sinalizar_leitor_indisponivel(self) -> None:
        """Valida que o conector consegue distinguir recusa de indisponibilidade."""
        provider = ConectorComLeitorMorto()
        verificacao = provider.verify("amostra", _template())
        self.assertFalse(verificacao.matched)
        self.assertFalse(verificacao.device_available)

    def test_erro_de_dispositivo_e_um_value_error(self) -> None:
        """Valida que o erro novo continua capturável por `except ValueError`.

        As rotas tratam falha de registro com `except ValueError`; herdar mantém o
        comportamento existente e ainda permite distinguir o caso de hardware.
        """
        self.assertTrue(issubclass(BiometricDeviceUnavailableError, ValueError))


class SondaDoLeitorTests(unittest.TestCase):
    """A sonda precisa informar o estado do leitor sem derrubar a aplicação."""

    def test_provider_sem_self_test_e_reportado_como_nao_suportado(self) -> None:
        """Valida que conector sem `self_test` não é tratado como falha."""
        estado, _ = probe_biometric_provider(MockBiometricProvider())
        self.assertEqual(estado, "nao-suportado")

    def test_provider_saudavel_e_reportado_como_ok(self) -> None:
        """Valida o caminho feliz da sonda."""
        estado, _ = probe_biometric_provider(ConectorConforme())
        self.assertEqual(estado, "ok")

    def test_leitor_morto_e_reportado_como_indisponivel(self) -> None:
        """Valida que `self_test` falso vira estado de indisponibilidade."""
        estado, _ = probe_biometric_provider(ConectorComLeitorMorto())
        self.assertEqual(estado, "indisponivel")

    def test_excecao_no_self_test_nao_propaga(self) -> None:
        """Valida que SDK que estoura na sondagem não derruba `/readyz`."""
        estado, detalhe = probe_biometric_provider(ConectorQueExplodeNoSelfTest())
        self.assertEqual(estado, "indisponivel")
        self.assertIn("device handle", detalhe)


class ConectorQueExplodeNoVerify:
    """Viola a cláusula que proíbe `verify` de levantar exceção."""

    provider_name = "verify-explosivo"

    def enroll(self, sample: str) -> BiometricTemplate:
        """Irrelevante para o teste."""
        return _template()

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Estoura em vez de recusar — o erro que o verificador precisa pegar."""
        raise RuntimeError("template de provider desconhecido")


class ConectorComEnrollErrado:
    """Viola a cláusula que exige `ValueError` em falha de captura."""

    provider_name = "enroll-errado"

    def enroll(self, sample: str) -> BiometricTemplate:
        """Levanta o tipo errado — a rota não converteria em mensagem ao operador."""
        raise RuntimeError("falha de captura")

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Irrelevante para o teste."""
        return BiometricVerification(matched=False, score=0.0, provider=self.provider_name)


class VerificadorDeConformidadeTests(unittest.TestCase):
    """O verificador precisa aprovar o conector correto e reprovar cada violação.

    É a ferramenta que o fornecedor roda sozinho e o TI usa como critério de aceite,
    então um falso 'aprovado' aqui é pior que não ter a ferramenta.
    """

    BASE = "tests.test_biometric_integration:"

    def test_conector_conforme_e_aprovado(self) -> None:
        """Valida que o conector de referência passa em todas as verificações."""
        resultados = verificar_provider.executar(
            self.BASE + "ConectorConforme", amostra="", amostra_errada=""
        )
        reprovados = [r.titulo for r in resultados if r.reprovado]
        self.assertEqual(reprovados, [])

    def test_conector_com_contrato_quebrado_e_reprovado_no_boot(self) -> None:
        """Valida que a reprovação de boot encerra a bateria com diagnóstico único."""
        resultados = verificar_provider.executar(
            self.BASE + "ConectorComAssinaturaErrada", amostra="", amostra_errada=""
        )
        self.assertEqual(len(resultados), 1)
        self.assertTrue(resultados[0].reprovado)
        self.assertIn("enroll", resultados[0].detalhe)

    def test_verify_que_levanta_excecao_e_reprovado(self) -> None:
        """Valida a detecção da violação mais provável na prática.

        Um conector que estoura ao receber template `mock-token` quebra o atendimento de
        todo paciente cadastrado na fase de demonstração.
        """
        resultado = verificar_provider.verificar_recusa_de_template_alheio(
            ConectorQueExplodeNoVerify()  # type: ignore[arg-type]
        )
        self.assertTrue(resultado.reprovado)
        self.assertIn("RuntimeError", resultado.detalhe)

    def test_enroll_com_excecao_errada_e_reprovado(self) -> None:
        """Valida que exceção fora de `ValueError` em `enroll` reprova."""
        resultado = verificar_provider.verificar_erro_de_enroll(
            ConectorComEnrollErrado()  # type: ignore[arg-type]
        )
        self.assertTrue(resultado.reprovado)
        self.assertIn("ValueError", resultado.detalhe)

    def test_amostra_acima_do_limite_e_reprovada(self) -> None:
        """Valida que captura maior que o limite do sistema é apontada pelo verificador."""
        resultado = verificar_provider.verificar_limite_de_amostra(
            "x" * (MAX_BIOMETRIC_SAMPLE_LENGTH + 1)
        )
        self.assertTrue(resultado.reprovado)

    def test_concorrencia_de_conector_seguro_passa(self) -> None:
        """Valida que o teste de concorrência não acusa falso positivo em conector correto."""
        resultado = verificar_provider.verificar_concorrencia(
            ConectorConforme(), threads=4  # type: ignore[arg-type]
        )
        self.assertFalse(resultado.reprovado)


class RegistroDePresencaComLeitorMortoTests(unittest.TestCase):
    """O fluxo real precisa orientar a recepção de forma diferente quando o leitor morre."""

    def setUp(self) -> None:
        """Cria um paciente com biometria e prepara um serviço com o leitor morto."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"biometria_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        self.exports_dir = self.base_path / "exports"
        require_postgres_url()
        drop_test_schema(self.database_path)

        self.patient_service = PatientService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=MockBiometricProvider(),
            initialize_runtime=True,
        )
        self.patient = self.patient_service.create_patient(
            full_name="Joana Ferreira",
            document_id="PRONT-BIO-1",
            birth_date="03/04/1975",
            phone="31988887777",
            notes="",
            biometric_sample="amostra-correta",
        )

    def tearDown(self) -> None:
        """Derruba o schema e limpa os artefatos temporários."""
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def _attendance_service(self, provider: object) -> AttendanceService:
        """Monta um serviço de presença com o conector informado."""
        return AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=provider,  # type: ignore[arg-type]
            initialize_runtime=True,
        )

    def test_enrollment_hides_provider_errors(self) -> None:
        from unittest.mock import patch

        with patch.object(self.patient_service.biometric_provider, "enroll", side_effect=ValueError("interno")):
            self.assertRaisesRegex(
                ValueError, "^Não foi possível cadastrar a biometria", self.patient_service.create_patient,
                full_name="Paciente Teste", document_id="PRONT-BIO-2", birth_date="03/04/1975",
                phone="31988887777", notes="", biometric_sample="teste",
            )

    def test_inconsistent_biometric_result_denies_attendance(self) -> None:
        from unittest.mock import patch

        service = self._attendance_service(MockBiometricProvider())
        results = [
            BiometricVerification(True, 0.9, "mock-token", device_available=False),
            BiometricVerification(True, float("nan"), "mock-token"),
            BiometricVerification(True, 0.9, "outro"),
        ]
        for result in results:
            self._assert_refused(service, result)
        self.assertEqual(service.count_records(), 0)
        self.assertFalse(list(self.exports_dir.rglob("*.brec")))
        with patch.object(service.biometric_provider, "verify", side_effect=ValueError("interno")):
            self.assertRaisesRegex(BiometricDeviceUnavailableError, "indisponível", service.register_attendance,
                                   patient_id=self.patient.id, biometric_sample="teste")

    def _assert_refused(self, service, result) -> None:
        from unittest.mock import patch

        with patch.object(service.biometric_provider, "verify", return_value=result):
            self.assertRaises(ValueError, service.register_attendance, patient_id=self.patient.id, biometric_sample="teste")

    def test_leitor_indisponivel_produz_erro_especifico(self) -> None:
        """Valida que falha de hardware levanta o erro dedicado, com orientação distinta.

        Sem isso, a recepção recebe 'Falha na validação biométrica. Tente novamente.' —
        a mesma mensagem do dedo errado — e fica tentando com o paciente na fila.
        """
        service = self._attendance_service(ConectorComLeitorMorto())
        assert self.patient.id is not None
        with self.assertRaises(BiometricDeviceUnavailableError) as contexto:
            service.register_attendance(
                patient_id=self.patient.id,
                biometric_sample="amostra-correta",
                notes="",
            )
        mensagem = str(contexto.exception)
        self.assertIn("indisponível", mensagem.lower())
        self.assertNotIn("Tente novamente", mensagem)

    def test_digital_recusada_mantem_a_mensagem_original(self) -> None:
        """Valida que a recusa comum não foi alterada — só o caso de hardware é novo."""
        service = self._attendance_service(MockBiometricProvider())
        assert self.patient.id is not None
        with self.assertRaises(ValueError) as contexto:
            service.register_attendance(
                patient_id=self.patient.id,
                biometric_sample="amostra-errada",
                notes="",
            )
        self.assertNotIsInstance(contexto.exception, BiometricDeviceUnavailableError)
        self.assertIn("Tente novamente", str(contexto.exception))


if __name__ == "__main__":
    unittest.main()
