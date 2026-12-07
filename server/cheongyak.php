<?php
// 청약 정보 검색 화면. 비밀번호(main)를 통과해야 보여준다.
//   cheongyak.php         화면 (앱 폴더의 view_cheongyak.html)
//   cheongyak.php?data=1  데이터 (PC의 cheongyak_collect.py가 앱 폴더에 올린 cy_data.json). 검색·필터는 화면에서 한다.
$APP = require __DIR__ . '/app_path.php';
require $APP . '/auth.php';
if (isset($_GET['data'])) {
    sa_require_api('main');
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    $f = $APP . '/cy_data.json';
    if (!is_file($f)) { http_response_code(404); echo '{"items":[],"missing":true}'; exit; }
    if (function_exists('ob_gzhandler') && !ini_get('zlib.output_compression')) { ob_start('ob_gzhandler'); }
    readfile($f);
    exit;
}
sa_require_page('main', '청약 물건');
header('Content-Type: text/html; charset=utf-8');
header('Cache-Control: no-store');
readfile($APP . '/view_cheongyak.html');
