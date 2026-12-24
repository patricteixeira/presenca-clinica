# Qualidade e testes

## Ambiente

A suíte usa `unittest` e pode ser executada por `pytest`. Os testes de
integração usam PostgreSQL. Cada caso recebe um schema temporário dentro
do banco de teste. Os casos específicos de DPAPI exigem Windows.

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt
$env:APP_TEST_DATABASE_URL = "postgresql://usuario:senha@localhost:5432/presenca_clinica_test"
python -m pytest -q tests
```

## Regressões de identidade e isolamento

- `test_config.py` cobre a conexão explícita, o contexto de proteção e a sessão.
- `test_cli.py` e `test_two_factor.py` conferem o nome no terminal e no autenticador.
- `test_web.py` cobre o login, o símbolo, o comprovante e a ficha com e sem unidade.
- `test_services.py` verifica os dados usados para montar a ficha.
- `test_seed_scripts.py` verifica as proteções dos scripts de demonstração.

O [manual de testes](manutencao/07-testes-e-gate.md) detalha os demais módulos.

## Validação estática e execução

```bash
python -m flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics
python -m flake8 . --count --max-complexity=10 --max-line-length=127 --statistics
python -m pyright --pythonplatform Linux app
python -m pyright --pythonplatform Windows app
python -m compileall app tests scripts -q
python -m pytest -q
```

Para cobertura, em vez de repetir a execução simples:

```bash
python -m coverage run --source=app -m pytest -q
python -m coverage report --show-missing
```

Medições estáticas:

```bash
python -m radon cc app -s -a
python -m radon mi app -s
```

O conjunto do CI também audita `requirements.txt` e `requirements.lock`, constrói
a imagem e testa prontidão. O workflow roda por push/PR para main, sem agendamento.
Prova de CI é o resultado de uma execução identificada, não a presença do YAML.

## Limites

O limitador de requisições opera na memória de uma instância. Os testes
automatizados com o simulador não medem o desempenho de um leitor físico.
Consulte o [roteiro de integração](configurar-leitor.md) antes de usar hardware.
