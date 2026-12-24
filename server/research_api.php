<?php
// research 페이지용 API: 주소 → 태양광 적합성 조사 (solar_lib.php: research.py 를 PHP로 옮긴 것)
//   GET q=주소 [&pnu=후보 필지번호]
// 같은 주소는 하루 동안 결과 재사용, IP당 분당 6회 제한 (API 남용 방지). 로그인(research)한 경우에만.
$APP = require __DIR__ . '/app_path.php';
require $APP . '/auth.php';
sa_require_api('research');
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
@set_time_limit(120);
$q = isset($_GET['q']) ? trim((string)$_GET['q']) : '';
$pnu = isset($_GET['pnu']) ? preg_replace('/\D/', '', (string)$_GET['pnu']) : '';
if ($q === '' || strlen($q) > 300) { http_response_code(400); echo '{"ok":false,"error":"주소를 입력하세요"}'; exit; }

$cdir = $APP . '/research_cache';
if (!is_dir($cdir)) { @mkdir($cdir, 0755, true); }
$key = md5('v2|' . $q . '|' . $pnu);  // 결과 형식이 바뀌면 v 를 올린다 (어제 결과가 옛 형식으로 나오지 않게)
$cf = $cdir . '/' . $key . '.php';  // .php + 첫 줄 exit: 웹으로 열어도 내용이 보이지 않게
if (is_file($cf) && time() - filemtime($cf) < 86400) {
    echo substr(file_get_contents($cf), strlen("<?php exit; ?>\n")); exit;
}

// 분당 6회 제한
$ip = preg_replace('/[^0-9a-fA-F:.]/', '', $_SERVER['REMOTE_ADDR']);
$rf = $cdir . '/rate_' . md5($ip) . '.php';
$now = time();
$hits = array();
if (is_file($rf)) {
    $hits = array_filter(explode(',', substr(file_get_contents($rf), strlen("<?php exit; ?>\n"))), function ($t) use ($now) { return $t && $now - intval($t) < 60; });
}
if (count($hits) >= 6) { http_response_code(429); echo '{"ok":false,"error":"잠시 후 다시 시도하세요 (분당 6회)"}'; exit; }
$hits[] = $now;
file_put_contents($rf, "<?php exit; ?>\n" . implode(',', $hits));

require $APP . '/solar_lib.php';
try {
    $d = sl_research($q, $pnu ?: null);
} catch (Exception $e) {
    http_response_code(502);
    echo json_encode(array('ok' => false, 'error' => '조사 중 오류: ' . $e->getMessage()), JSON_UNESCAPED_UNICODE); exit;
}
unset($d['rings']);
$json = json_encode($d, JSON_UNESCAPED_UNICODE);
if (!empty($d['ok'])) { file_put_contents($cf, "<?php exit; ?>\n" . $json); }
echo $json;
