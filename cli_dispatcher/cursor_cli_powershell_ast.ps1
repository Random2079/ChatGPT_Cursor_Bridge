$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
function Read-Syntax($source) {
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseInput($source, [ref]$tokens, [ref]$errors)

# Windows PowerShell recognizes chain tokens but does not support chain syntax.
# For policy analysis, check both sides as separate statements. The input sent
# to Cursor is never rewritten. No other parser error is recoverable here.
if ($errors.Count -gt 0 -and $PSVersionTable.PSVersion.Major -lt 7) {
    $chains = @($tokens | Where-Object { $_.Kind -in 'AndAnd', 'OrOr' })
    if ($chains.Count -eq $errors.Count -and -not @($errors | Where-Object ErrorId -ne InvalidEndOfLine).Count) {
        foreach ($chain in $chains) {
            $start = $chain.Extent.StartOffset
            $source = $source.Substring(0, $start) + '; ' + $source.Substring($start + 2)
        }
        $ast = [System.Management.Automation.Language.Parser]::ParseInput($source, [ref]$tokens, [ref]$errors)
    }
}

function Send-Result($issue, $operations) {
    @{ error = $issue; operations = @($operations) } | ConvertTo-Json -Compress -Depth 6
}

if ($errors.Count) { Send-Result 'powershell_parse_error' @(); return }
if ($ast.ScriptRequirements -or $ast.UsingStatements -or $ast.ParamBlock -or
    $ast.DynamicParamBlock -or $ast.BeginBlock -or $ast.ProcessBlock -or $ast.CleanBlock -or
    $ast.Attributes -or $ast.EndBlock.Traps -or
    @($tokens | Where-Object { $_.Text -eq '--%' }).Count) {
    Send-Result 'unsupported_script_structure' @(); return
}
Send-Result '' @(Get-Operations $ast.EndBlock.Statements $true)
}

function Get-Literal($element) {
    if ($element -is [System.Management.Automation.Language.StringConstantExpressionAst] -and
        $element.StringConstantType -in 'BareWord', 'SingleQuoted', 'DoubleQuoted') {
        return $element.Value
    }
    if ($element -is [System.Management.Automation.Language.ConstantExpressionAst] -and
        $element.Extent.Text -cmatch '^\d+$') { return $element.Extent.Text }
    if ($element -is [System.Management.Automation.Language.CommandParameterAst]) {
        if ($null -eq $element.Argument) { return $element.Extent.Text }
        return $null
    }
    if ($element -is [System.Management.Automation.Language.ArrayLiteralAst] -and
        $element.Extent.Text -cmatch '^[\w-]+(,[\w-]+)+$') { return $element.Extent.Text }
    return $null
}

function Test-FailureFallback($statement) {
    if ($statement.Clauses.Count -ne 1 -or $statement.ElseClause -or $statement.Clauses[0].Item2.Traps) { return $false }
    $condition = $statement.Clauses[0].Item1
    if ($condition -isnot [System.Management.Automation.Language.PipelineAst] -or
        $condition.PipelineElements.Count -ne 1) { return $false }
    $element = $condition.PipelineElements[0]
    return ($element -is [System.Management.Automation.Language.CommandExpressionAst] -and
            -not $element.Redirections.Count -and
            $element.Expression -is [System.Management.Automation.Language.UnaryExpressionAst] -and
            $element.Expression.TokenKind -eq 'Not' -and
            $element.Expression.Child -is [System.Management.Automation.Language.VariableExpressionAst] -and
            $element.Expression.Child.VariablePath.UserPath -ceq '?')
}

function Get-Operations($statements, $allowFallback) {
    foreach ($statement in $statements) {
        if ($allowFallback -and $statement -is [System.Management.Automation.Language.IfStatementAst] -and
            (Test-FailureFallback $statement)) {
            Get-Operations $statement.Clauses[0].Item2.Statements $false
            continue
        }
        if ($statement -isnot [System.Management.Automation.Language.PipelineAst] -or $statement.Background) {
            @{ reasons = @('unsupported_statement') }; continue
        }
        $piped = $false
        foreach ($command in $statement.PipelineElements) {
            $operation = @{ piped = $piped; reasons = @(); words = @(); literal = ''; quotedArguments = $false }
            $piped = $true
            if ($command -isnot [System.Management.Automation.Language.CommandAst]) {
                $operation.reasons += 'dynamic_expression'
                if ($command.Redirections.Count) { $operation.reasons += 'unsupported_redirection' }
                $operation; continue
            }
            if ($command.InvocationOperator -eq 'Ampersand') { $operation.words += '&' }
            elseif ($command.InvocationOperator -ne 'Unknown') { $operation.reasons += 'unsupported_invocation' }
            foreach ($element in $command.CommandElements) {
                $literal = Get-Literal $element
                if ($null -eq $literal) { $operation.reasons += 'dynamic_argument'; continue }
                $operation.words += [string]$literal
            }
            # Only quoted literals. Keep bare words under the existing policy,
            # including denial of backtick escapes and line continuations.
            $arguments = @($command.CommandElements | Select-Object -Skip 1)
            $operation.quotedArguments = $arguments.Count -gt 0 -and -not @($arguments | Where-Object {
                $_ -isnot [System.Management.Automation.Language.StringConstantExpressionAst] -or
                $_.StringConstantType -notin 'SingleQuoted', 'DoubleQuoted' -or
                $_.Extent.Text.Contains([char]96)
            }).Count
            $operation.literal = ($command.CommandElements | ForEach-Object { $_.Extent.Text }) -join ' '
            foreach ($redirection in $command.Redirections) {
                if ($redirection -is [System.Management.Automation.Language.FileRedirectionAst]) {
                    # PowerShell recognizes the null variable as a discard sink.
                    if ($redirection.FromStream -ne 'Error' -or $redirection.Append -or
                        $redirection.Location -isnot [System.Management.Automation.Language.VariableExpressionAst] -or
                        $redirection.Location.VariablePath.UserPath -cne 'null') {
                        $operation.reasons += 'file_redirection'
                    }
                } elseif ($redirection -isnot [System.Management.Automation.Language.MergingRedirectionAst] -or
                          $redirection.FromStream -ne 'Error' -or $redirection.ToStream -ne 'Output') {
                    $operation.reasons += 'unsupported_redirection'
                }
            }
            $operation
        }
    }
}
while ($null -ne ($line = [Console]::ReadLine())) {
    try { [Console]::WriteLine((Read-Syntax (ConvertFrom-Json -InputObject $line).source)) }
    catch { [Console]::WriteLine('{"error":"powershell_parser_unavailable","operations":[]}') }
}
