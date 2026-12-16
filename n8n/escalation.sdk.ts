import { workflow, trigger, node, sticky, newCredential, placeholder, expr } from '@n8n/workflow-sdk';

const intake = trigger({
  type: 'n8n-nodes-base.webhook',
  version: 2.1,
  config: {
    name: 'QA report intake',
    parameters: { httpMethod: 'POST', path: 'qa-release-gate', authentication: 'headerAuth', responseMode: 'onReceived' },
    credentials: { httpHeaderAuth: newCredential('QA webhook token') }
  },
  output: [{ body: { recommendation: 'NO-GO', candidate: 'https://example.test/rc/', findings: [{ title: 'Place order button missing', severity: 'critical', page: 'checkout.html', evidence: 'buttons: [] ', expected: 'Place order', actual: 'none' }] } }]
});

const split = node({
  type: 'n8n-nodes-base.code',
  version: 2,
  config: { name: 'Split findings', parameters: { mode: 'runOnceForAllItems', language: 'javaScript', jsCode: "const run = $input.first().json.body || $input.first().json;\nconst findings = run.findings || [];\nreturn findings.map((f, i) => ({ json: {\n  ...f,\n  n: i + 1,\n  total: findings.length,\n  recommendation: run.recommendation,\n  candidate: run.candidate,\n  issueTitle: ('[QA ' + f.severity + '] ' + f.title).slice(0, 200),\n  issueBody: [\n    '**Page:** ' + f.page,\n    '**Expected:** ' + f.expected,\n    '**Actual:** ' + f.actual,\n    '',\n    '**Evidence**',\n    '```',\n    String(f.evidence || '').slice(0, 3000),\n    '```',\n    '',\n    'Found by the AI Test Engineer. Release gate: ' + run.recommendation + ' for ' + run.candidate,\n  ].join('\\n'),\n} }));" } },
  output: [{ title: 'Place order button missing', severity: 'critical', issueTitle: '[QA critical] Place order button missing', issueBody: '...', recommendation: 'NO-GO' }]
});

const issue = node({
  type: 'n8n-nodes-base.github',
  version: 1.1,
  config: {
    name: 'Open GitHub issue',
    onError: 'continueRegularOutput',
    parameters: {
      resource: 'issue',
      operation: 'create',
      authentication: 'accessToken',
      owner: { __rl: true, mode: 'name', value: placeholder('GitHub owner of the app repo') },
      repository: { __rl: true, mode: 'name', value: placeholder('App repository name') },
      title: expr('{{ $json.issueTitle }}'),
      body: expr('{{ $json.issueBody }}'),
      labels: [{ label: 'qa-agent' }, { label: expr('{{ "severity:" + $json.severity }}') }]
    },
    credentials: { githubApi: newCredential('GitHub') }
  },
  output: [{ number: 12, html_url: 'https://github.com/owner/repo/issues/12' }]
});

const criticalOnly = node({
  type: 'n8n-nodes-base.filter',
  version: 2.3,
  config: {
    name: 'Critical only',
    parameters: {
      conditions: {
        combinator: 'and',
        options: { caseSensitive: true, leftValue: '', typeValidation: 'strict', version: 2 },
        conditions: [{ leftValue: expr('{{ $json.severity }}'), rightValue: 'critical', operator: { type: 'string', operation: 'equals' } }]
      }
    }
  },
  output: [{ title: 'Place order button missing', severity: 'critical', recommendation: 'NO-GO' }]
});

const call = node({
  type: 'n8n-nodes-base.twilio',
  version: 1,
  config: {
    name: 'Phone the release owner',
    executeOnce: true,
    onError: 'continueRegularOutput',
    parameters: {
      resource: 'call',
      operation: 'make',
      from: placeholder('Your Twilio number, e.g. +15550001111'),
      to: placeholder('Release owner phone, e.g. +15550002222'),
      twiml: false,
      message: expr("Release gate alert. {{ $(\"Split findings\").all().filter(i => i.json.severity === \"critical\").length }} critical defects found in the release candidate. Recommendation: {{ $json.recommendation }}. First critical issue: {{ $json.title }}.")
    },
    credentials: { twilioApi: newCredential('Twilio') }
  },
  output: [{ sid: 'CA123', status: 'queued' }]
});

const note = sticky(
  '## Release-gate escalation\nThe agent POSTs findings.json here (`--webhook`). Every finding becomes a labelled GitHub issue with its evidence; if any finding is **critical**, the release owner gets ONE phone call (pattern from the n8n multi-site monitoring template, which escalates outages by phone).',
  [split, issue, criticalOnly, call],
  { color: 4 }
);

export default workflow('qa-escalation', 'AI Test Engineer: release-gate escalation')
  .add(intake).to(split)
  .add(split).to(issue)
  .add(split).to(criticalOnly).to(call)
  .add(note);
