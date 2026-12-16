const run = $input.first().json.body || $input.first().json;
const findings = run.findings || [];
return findings.map((f, i) => ({ json: {
  ...f,
  n: i + 1,
  total: findings.length,
  recommendation: run.recommendation,
  candidate: run.candidate,
  issueTitle: ('[QA ' + f.severity + '] ' + f.title).slice(0, 200),
  issueBody: [
    '**Page:** ' + f.page,
    '**Expected:** ' + f.expected,
    '**Actual:** ' + f.actual,
    '',
    '**Evidence**',
    '```',
    String(f.evidence || '').slice(0, 3000),
    '```',
    '',
    'Found by the AI Test Engineer. Release gate: ' + run.recommendation + ' for ' + run.candidate,
  ].join('\n'),
} }));
