"""Harness de avaliacao do Aegis.

Marcando ``evals`` como pacote regular, o mesmo arquivo nao e mais visto pelo
mypy com dois nomes de modulo (``run_eval`` e ``evals.run_eval``), o que
derrubava a checagem ``mypy src evals``.
"""
