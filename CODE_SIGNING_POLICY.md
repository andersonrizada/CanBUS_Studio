# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

*Política de assinatura de código do CANBUS Studio.*

## O que é assinado

Somente binários produzidos por este projeto, compilados a partir deste repositório pelo
workflow [`.github/workflows/release.yml`](.github/workflows/release.yml) em agentes hospedados
pelo GitHub:

| Arquivo | Origem |
|---|---|
| `CANBUS-Studio.exe` | Executável do aplicativo (PyInstaller), em `CANBUS-Studio-X.Y.Z-Portable-x64.zip` e dentro do instalador |
| `CANBUS-Studio-Setup-X.Y.Z-x64.exe` | Instalador (Inno Setup) |

Bibliotecas de terceiros incluídas nos pacotes (Qt/PySide6, runtime Python, libusb e demais
dependências listadas em [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md)) são distribuídas
como recebidas de seus projetos de origem e **não** são assinadas com este certificado.

## Equipe e papéis

| Papel | Membros |
|---|---|
| Committers e reviewers | [Anderson Dantas Duarte (@andersonrizada)](https://github.com/andersonrizada) |
| Approvers | [Anderson Dantas Duarte (@andersonrizada)](https://github.com/andersonrizada) |

- **Committers** podem alterar o código-fonte diretamente.
- **Reviewers** revisam toda contribuição externa (pull requests) antes do merge.
- **Approvers** aprovam manualmente cada solicitação de assinatura na SignPath.

Todos os membros usam autenticação multifator no GitHub e na SignPath.

## Privacy policy

This program will not transfer any information to other networked systems unless specifically
requested by the user or the person installing or operating it.

*O CANBUS Studio não transfere nenhuma informação para outros sistemas em rede, a menos que isso
seja solicitado explicitamente pelo usuário ou por quem o instala ou opera* (por exemplo, ao
escolher o adaptador "UDP multicast", que troca frames CAN na rede local por decisão do usuário).
Não há telemetria, verificação automática de atualizações nem coleta de dados.

## Verificação

Para conferir a assinatura de um arquivo baixado, no PowerShell:

```powershell
Get-AuthenticodeSignature .\CANBUS-Studio-Setup-X.Y.Z-x64.exe | Format-List Status, SignerCertificate
```

O resultado esperado é `Status : Valid`. Os checksums SHA-256 de cada versão estão no arquivo
`SHA256SUMS.txt` da respectiva [release](https://github.com/andersonrizada/CanBUS_Studio/releases).
