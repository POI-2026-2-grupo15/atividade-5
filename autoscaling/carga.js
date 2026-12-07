import http from 'k6/http';
import exec from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';

const { app, url, corpo, linhas, rps, aquecimento, duracao, timeout, vus, sonda } =
  JSON.parse(__ENV.PERFIL_ATIVIDADE5);
const inicio = new Counter('cenario_inicio_ms');
const enviadas = new Counter('cenario_enviadas');
const latencia = new Trend('cenario_latencia_ms', true);

export const options = {
  scenarios: {
    carga: {
      executor: 'constant-arrival-rate',
      rate: rps,
      timeUnit: '1s',
      duration: `${aquecimento + duracao}s`,
      preAllocatedVUs: vus,
      gracefulStop: `${timeout + 2}s`,
    },
  },
  systemTags: ['status', 'error_code', 'scenario'],
  maxRedirects: 0,
  discardResponseBodies: false,
};

const fronteira = 'grupo15-atividade5-csv';

function CSV(deslocamento) {
  const linhasCSV = ['id,name,email,description'];
  for (let i = deslocamento; i < deslocamento + linhas; i += 1) {
    linhasCSV.push(`${i},Pessoa ${i},p${i}@example.invalid,${'dados '.repeat(20)}`);
  }
  return linhasCSV.join('\n') + '\n';
}

function multipart() {
  const partes = [0, Math.floor(linhas / 2)].map((offset, i) =>
    `--${fronteira}\r\nContent-Disposition: form-data; name="files"; filename="parte-${i}.csv"\r\n` +
    `Content-Type: text/csv\r\n\r\n${CSV(offset)}\r\n`);
  return partes.join('') + `--${fronteira}--\r\n`;
}

const memoria = app === 'memory-bound';
const payload = memoria ? multipart() : JSON.stringify(corpo);

function validar(resposta) {
  if (resposta.status !== 200) return false;
  try {
    const dados = resposta.json();
    if (memoria) {
      return dados.files_processed === 2 && dados.records_received === 2 * linhas &&
        dados.unique_records === linhas + Math.floor(linhas / 2);
    }
    if (app === 'io-bound') return dados.size_kb === corpo.size_kb && dados.verified === true;
    return dados.total_processed_mb === corpo.data_size_mb * corpo.iterations &&
      typeof dados.digest === 'string' && dados.digest.length > 0;
  } catch (_) {
    return false;
  }
}

function requisicao() {
  return http.post(url, payload, {
    headers: {
      'Content-Type': memoria ? `multipart/form-data; boundary=${fronteira}` : 'application/json',
    },
    timeout: `${timeout}s`,
  });
}

export function setup() {
  if (sonda && !validar(requisicao())) exec.test.abort('API ou payload incompatível com o cenário');
}

export default function () {
  if (sonda) return;
  const agora = Date.now();
  const fase = agora - exec.scenario.startTime < aquecimento * 1000 ? 'aquecimento' : 'medicao';
  if (exec.scenario.iterationInTest === 0) inicio.add(exec.scenario.startTime);
  enviadas.add(1, { fase });
  const inicioHTTP = Date.now();
  const resposta = requisicao();
  const tempoHTTP = Date.now() - inicioHTTP;
  const codigo = resposta.error_code;
  let resultado = 'ok';
  if (codigo === 1050 || codigo === 1211) resultado = 'timeout';
  else if (resposta.status === 0) resultado = 'rede';
  else if (resposta.status < 200 || resposta.status >= 300) resultado = 'http';
  else if (!validar(resposta)) resultado = 'contrato';
  latencia.add(tempoHTTP, { fase, resultado, status: String(resposta.status) });
}
