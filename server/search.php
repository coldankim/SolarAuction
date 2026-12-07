<?php
// 경매·공매 물건 검색 화면 + 데이터 (로그인(main)한 경우에만)
//   (없음)     화면 (앱 폴더 view_search.html)
//   ?meta=1    시도별 건수·시군구·용도 목록 (srch_meta.json)
//   ?f=41      그 시도의 물건 목록 (srch_41.json). 거르기·정렬은 브라우저에서
// 데이터는 PC의 search_collect.py가 만들어 pc_run.py가 앱 폴더로 올린다.
$APP = require __DIR__ . '/app_path.php';
require $APP . '/auth.php';

function srch_send($file, $maxAge) {
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: private, max-age=' . $maxAge);
    if (!is_file($file)) { http_response_code(404); echo '{"ok":false,"error":"아직 검색 데이터가 없습니다"}'; exit; }
    header('Last-Modified: ' . gmdate('D, d M Y H:i:s', filemtime($file)) . ' GMT');
    if (extension_loaded('zlib')) ob_start('ob_gzhandler');  // 호스팅이 자동 압축을 안 해서 직접 (용량 1/5 정도)
    readfile($file);
    exit;
}

if (isset($_GET['meta'])) {
    sa_require_api('main');
    srch_send($APP . '/srch_meta.json', 0);
}
if (isset($_GET['f'])) {
    sa_require_api('main');
    if (!preg_match('/^\d{2}$/', (string)$_GET['f'])) { http_response_code(400); exit; }
    srch_send($APP . '/srch_' . $_GET['f'] . '.json', 600);
}
sa_require_page('main', '경매 공매 물건');
header('Content-Type: text/html; charset=utf-8');
header('Cache-Control: no-store');
readfile($APP . '/view_search.html');
