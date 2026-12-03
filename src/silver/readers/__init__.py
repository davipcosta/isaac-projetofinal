"""Leitores das fontes da Bronze para a Silver (SIDRA, API de Localidades e planilha do SINISA).

Os leitores só **leem** os arquivos brutos como dados (JSON e XML da planilha); nada que venha deles é executado.
Cada leitor devolve um `pandas.DataFrame` com colunas nomeadas e tipadas e falha com mensagem que identifica o
arquivo e a célula quando o conteúdo contraria o que a configuração supõe.
"""
