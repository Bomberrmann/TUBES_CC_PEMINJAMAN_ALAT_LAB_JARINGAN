import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE_URL || 'http://localhost:8080';
const JSON_HEADERS = { headers: { 'Content-Type': 'application/json' } };

export const options = {
  vus: Number(__ENV.VUS || 50),
  duration: __ENV.DURATION || '30s',
  thresholds: {
    http_req_duration: ['p(95)<300'], // target README: p95 < 300 ms
    http_req_failed: ['rate<0.01'],   // target README: error < 1%
  },
};

// 409 (stok habis) adalah penolakan yang benar, bukan error server.
http.setResponseCallback(http.expectedStatuses(200, 201, 409));

export function setup() {
  return { itemIds: http.get(`${BASE}/items`).json('data').map((i) => i.id) };
}

export default function ({ itemIds }) {
  // 90% baca katalog, 10% siklus pinjam -> kembali -> hapus log (data balik seperti semula)
  if (Math.random() < 0.9) {
    check(http.get(`${BASE}/items`), { 'GET /items 200': (r) => r.status === 200 });
    return;
  }

  const itemId = itemIds[Math.floor(Math.random() * itemIds.length)];
  const borrow = http.post(
    `${BASE}/borrow`,
    JSON.stringify({ item_id: itemId, borrower_name: `k6 VU ${__VU}`, borrower_nim: '1010123000', quantity: 1 }),
    JSON_HEADERS,
  );
  check(borrow, { 'POST /borrow 201/409': (r) => r.status === 201 || r.status === 409 });
  if (borrow.status !== 201) return;

  const id = borrow.json('data.id');
  // tag "name" supaya URL ber-ID dihitung sebagai satu metrik
  check(http.put(`${BASE}/return/${id}`, null, { tags: { name: 'PUT /return/{id}' } }), {
    'PUT /return 200': (r) => r.status === 200,
  });
  http.del(`${BASE}/loans/${id}`, null, { tags: { name: 'DELETE /loans/{id}' } });
}
