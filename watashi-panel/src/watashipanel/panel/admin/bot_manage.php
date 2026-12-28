<?php

require_once __DIR__ . '/../config.php';
require_once __DIR__ . '/../function.php';
require_once __DIR__ . '/../botapi.php';

header('Content-Type: application/json; charset=UTF-8');
date_default_timezone_set('Asia/Tehran');
ini_set('default_charset', 'UTF-8');

function manageJson($status, $message, $data = [], $httpCode = 200)
{
    http_response_code($httpCode);
    echo json_encode(array(
        'status' => $status,
        'msg' => $message,
        'obj' => $data
    ), JSON_UNESCAPED_UNICODE);
    exit;
}

function manageMaskKey($value)
{
    $value = (string)$value;
    if (strlen($value) <= 8) {
        return $value === '' ? '' : '••••';
    }
    return substr($value, 0, 4) . '…' . substr($value, -4);
}

function managePdo()
{
    global $pdo;
    if (!$pdo instanceof PDO) {
        manageJson(false, 'Database is not connected', array(), 500);
    }
    return $pdo;
}

function manageRows($sql, $params = array())
{
    $stmt = managePdo()->prepare($sql);
    $stmt->execute($params);
    return $stmt->fetchAll(PDO::FETCH_ASSOC);
}

function manageExec($sql, $params = array())
{
    $stmt = managePdo()->prepare($sql);
    $stmt->execute($params);
    return $stmt->rowCount();
}

function manageColumns($table)
{
    static $cache = array();
    if (!isset($cache[$table])) {
        $out = array();
        foreach (manageRows("SHOW COLUMNS FROM `$table`") as $col) {
            $out[] = $col['Field'];
        }
        $cache[$table] = $out;
    }
    return $cache[$table];
}

function manageTableExists($table)
{
    if (!preg_match('/^[A-Za-z0-9_]+$/', $table)) {
        return false;
    }
    $rows = manageRows("SHOW TABLES LIKE '" . $table . "'");
    return count($rows) > 0;
}

$headers = function_exists('getallheaders') ? getallheaders() : array();
$token = '';
if (isset($headers['Token'])) {
    $token = trim((string)$headers['Token']);
} elseif (isset($headers['token'])) {
    $token = trim((string)$headers['token']);
} elseif (!empty($_SERVER['HTTP_TOKEN'])) {
    $token = trim((string)$_SERVER['HTTP_TOKEN']);
}
$hashFile = __DIR__ . '/hash.txt';
$expected = is_file($hashFile) ? trim((string)file_get_contents($hashFile)) : '';
if ($expected === '' || $token === '' || !hash_equals($expected, $token)) {
    manageJson(false, 'Unauthorized', array(), 401);
}

$rawBody = file_get_contents('php://input');
$body = array();
if (is_string($rawBody) && trim($rawBody) !== '') {
    $decoded = json_decode($rawBody, true);
    if (is_array($decoded)) {
        $body = $decoded;
    }
}
$in = array_merge($_GET, $body);
$action = isset($in['action']) ? (string)$in['action'] : 'status';

function manageVal($in, $key, $default = '')
{
    if (isset($in[$key]) && !is_array($in[$key])) {
        return trim((string)$in[$key]);
    }
    return $default;
}

function manageInt($in, $key, $default = 0)
{
    $v = manageVal($in, $key, (string)$default);
    return (int)$v;
}

switch ($action) {
    case 'status':
        $counts = array(
            'users' => 0,
            'panels' => 0,
            'products' => 0,
            'services' => 0,
            'payments_pending' => 0,
            'discounts' => 0,
            'admins' => 0
        );
        foreach (array(
            'users' => array('user', ''),
            'panels' => array('marzban_panel', ''),
            'products' => array('product', ''),
            'services' => array('invoice', ''),
            'discounts' => array('Discount', ''),
            'admins' => array('admin', '')
        ) as $key => $spec) {
            if (manageTableExists($spec[0])) {
                $rows = manageRows("SELECT COUNT(*) AS c FROM `{$spec[0]}`");
                $counts[$key] = (int)$rows[0]['c'];
            }
        }
        if (manageTableExists('Payment_report')) {
            $rows = manageRows("SELECT COUNT(*) AS c FROM Payment_report WHERE payment_Status IN ('0','unpaid','pending','awaiting')");
            $counts['payments_pending'] = (int)$rows[0]['c'];
        }
        $botInfo = array();
        $me = telegram('getMe', array());
        if (is_array($me) && !empty($me['ok']) && isset($me['result'])) {
            $botInfo = array(
                'id' => $me['result']['id'] ?? null,
                'username' => $me['result']['username'] ?? null,
                'first_name' => $me['result']['first_name'] ?? null
            );
        }
        $version = is_file(__DIR__ . '/../version') ? trim((string)file_get_contents(__DIR__ . '/../version')) : '3.8';
        manageJson(true, 'ok', array(
            'version' => $version !== '' ? $version : '3.8',
            'bot' => $botInfo,
            'counts' => $counts,
            'time' => date('c')
        ));
        break;

    case 'panels':
        $rows = manageTableExists('marzban_panel') ? manageRows("SELECT * FROM marzban_panel ORDER BY id ASC") : array();
        $out = array();
        foreach ($rows as $row) {
            $out[] = array(
                'id' => $row['id'] ?? null,
                'name_panel' => $row['name_panel'] ?? '',
                'type' => $row['type'] ?? '',
                'url_panel' => $row['url_panel'] ?? '',
                'status' => $row['status'] ?? '',
                'api_key_hint' => manageMaskKey($row['username_panel'] ?? ''),
                'agent' => $row['agent'] ?? '',
                'has_code_panel' => !empty($row['code_panel'])
            );
        }
        manageJson(true, 'ok', array('panels' => $out));
        break;

    case 'panel_save':
        $id = manageInt($in, 'id', 0);
        $name = manageVal($in, 'name_panel');
        $type = manageVal($in, 'type');
        $url = manageVal($in, 'url_panel');
        if ($name === '' || $type === '' || $url === '') {
            manageJson(false, 'name_panel, type and url_panel are required', array(), 422);
        }
        $cols = manageColumns('marzban_panel');
        $fields = array(
            'name_panel' => $name,
            'type' => $type,
            'url_panel' => $url,
            'username_panel' => manageVal($in, 'username_panel'),
            'password_panel' => manageVal($in, 'password_panel'),
            'agent' => manageVal($in, 'agent', 'f')
        );
        $fields = array_intersect_key($fields, array_flip($cols));
        if ($id > 0) {
            $set = array();
            $params = array();
            foreach ($fields as $k => $v) {
                if (($k === 'username_panel' || $k === 'password_panel') && $v === '') {
                    continue;
                }
                $set[] = "`$k` = ?";
                $params[] = $v;
            }
            $params[] = $id;
            manageExec("UPDATE marzban_panel SET " . implode(', ', $set) . " WHERE id = ?", $params);
        } else {
            if (empty($fields['username_panel'])) {
                manageJson(false, 'username_panel is required', array(), 422);
            }
            if (in_array('on_hold_test', $cols, true)) {
                $fields['on_hold_test'] = '0';
            }
            if (in_array('hide_user', $cols, true)) {
                $fields['hide_user'] = '0';
            }
            $keys = array_keys($fields);
            $sql = "INSERT INTO marzban_panel (`" . implode('`,`', $keys) . "`) VALUES (" . implode(',', array_fill(0, count($keys), '?')) . ")";
            manageExec($sql, array_values($fields));
            $id = (int)managePdo()->lastInsertId();
        }
        manageJson(true, 'Saved', array('id' => $id));
        break;

    case 'panel_delete':
        $id = manageInt($in, 'id', 0);
        if ($id < 1) {
            manageJson(false, 'id is required', array(), 422);
        }
        manageExec("DELETE FROM marzban_panel WHERE id = ?", array($id));
        manageJson(true, 'Deleted', array());
        break;

    case 'users':
        $search = manageVal($in, 'search');
        $limit = manageInt($in, 'limit', 25);
        $offset = manageInt($in, 'offset', 0);
        if ($limit < 1) {
            $limit = 25;
        }
        if ($limit > 100) {
            $limit = 100;
        }
        if ($offset < 0) {
            $offset = 0;
        }
        $where = '';
        $params = array();
        if ($search !== '') {
            $where = 'WHERE id LIKE :s OR username LIKE :s OR number LIKE :s';
            $params[':s'] = '%' . $search . '%';
        }
        $totalRows = manageRows("SELECT COUNT(*) AS c FROM user $where", $params);
        $total = (int)$totalRows[0]['c'];
        $stmt = managePdo()->prepare("SELECT id, username, number, Balance, User_Status, agent, register, affiliatescount FROM user $where ORDER BY register DESC LIMIT $limit OFFSET $offset");
        $stmt->execute($params);
        $users = $stmt->fetchAll(PDO::FETCH_ASSOC);
        manageJson(true, 'ok', array(
            'total' => $total,
            'limit' => $limit,
            'offset' => $offset,
            'users' => $users
        ));
        break;

    case 'user':
        $id = manageVal($in, 'id');
        if ($id === '') {
            manageJson(false, 'id is required', array(), 422);
        }
        $rows = manageRows("SELECT id, username, number, Balance, User_Status, agent, register, affiliatescount, affiliates, verify, cardpayment, step, score, namecustom, expire, maxbuyagent FROM user WHERE id = ?", array($id));
        if (!count($rows)) {
            manageJson(false, 'User not found', array(), 404);
        }
        $user = $rows[0];
        $orders = manageTableExists('invoice') ? manageRows("SELECT COUNT(*) AS c FROM invoice WHERE id_user = ?", array($id)) : array(array('c' => 0));
        $user['orders'] = (int)$orders[0]['c'];
        manageJson(true, 'ok', array('user' => $user));
        break;

    case 'user_action':
        $id = manageVal($in, 'id');
        $do = manageVal($in, 'do');
        if ($id === '' || $do === '') {
            manageJson(false, 'id and do are required', array(), 422);
        }
        $rows = manageRows("SELECT * FROM user WHERE id = ?", array($id));
        if (!count($rows)) {
            manageJson(false, 'User not found', array(), 404);
        }
        $user = $rows[0];
        $note = manageVal($in, 'text');
        if ($do === 'block') {
            manageExec("UPDATE user SET User_Status = 'block' WHERE id = ?", array($id));
            sendmessage($id, "⛔ حساب کاربری شما توسط مدیریت مسدود شد", null, 'HTML');
        } elseif ($do === 'active') {
            manageExec("UPDATE user SET User_Status = 'active' WHERE id = ?", array($id));
            sendmessage($id, "✅ حساب کاربری شما فعال شد", null, 'HTML');
        } elseif ($do === 'agent' || $do === 'noagent') {
            $val = $do === 'agent' ? 't' : 'f';
            manageExec("UPDATE user SET agent = ? WHERE id = ?", array($val, $id));
        } elseif ($do === 'balance_add' || $do === 'balance_sub' || $do === 'balance_set') {
            $amount = manageInt($in, 'amount', 0);
            if ($amount <= 0) {
                manageJson(false, 'amount must be positive', array(), 422);
            }
            $current = (int)$user['Balance'];
            if ($do === 'balance_add') {
                $new = $current + $amount;
                sendmessage($id, "💎 مبلغ " . number_format($amount) . " تومان به موجودی کیف پول شما اضافه شد.", null, 'HTML');
            } elseif ($do === 'balance_sub') {
                $new = $current - $amount;
                sendmessage($id, "⚠️ مبلغ " . number_format($amount) . " تومان از موجودی کیف پول شما کسر شد.", null, 'HTML');
            } else {
                $new = $amount;
                sendmessage($id, "💎 موجودی کیف پول شما به " . number_format($amount) . " تومان تغییر یافت.", null, 'HTML');
            }
            manageExec("UPDATE user SET Balance = ? WHERE id = ?", array($new, $id));
        } elseif ($do === 'message') {
            if ($note === '') {
                manageJson(false, 'text is required', array(), 422);
            }
            $res = sendmessage($id, "📥 پیام از مدیریت:\n\n" . $note, null, 'HTML');
            if (!is_array($res) || empty($res['ok'])) {
                manageJson(false, 'Telegram could not send the message', array(), 502);
            }
        } else {
            manageJson(false, 'Unknown action do', array(), 422);
        }
        manageJson(true, 'Done', array());
        break;

    case 'products':
        $rows = manageRows("SELECT * FROM product ORDER BY id ASC");
        $out = array();
        foreach ($rows as $row) {
            $out[] = array(
                'id' => $row['id'] ?? null,
                'code_product' => $row['code_product'] ?? '',
                'name_product' => $row['name_product'] ?? '',
                'price_product' => $row['price_product'] ?? '',
                'Volume_constraint' => $row['Volume_constraint'] ?? '',
                'Location' => $row['Location'] ?? '',
                'Service_time' => $row['Service_time'] ?? '',
                'category' => $row['category'] ?? '',
                'agent' => $row['agent'] ?? '',
                'note' => $row['note'] ?? '',
                'status' => $row['status'] ?? ''
            );
        }
        manageJson(true, 'ok', array('products' => $out));
        break;

    case 'product_save':
        $id = manageInt($in, 'id', 0);
        $name = manageVal($in, 'name_product');
        if ($name === '') {
            manageJson(false, 'name_product is required', array(), 422);
        }
        $cols = manageColumns('product');
        $fields = array(
            'name_product' => $name,
            'price_product' => manageVal($in, 'price_product', '0'),
            'Volume_constraint' => manageVal($in, 'Volume_constraint', '0'),
            'Location' => manageVal($in, 'Location', ''),
            'Service_time' => manageVal($in, 'Service_time', '30'),
            'category' => manageVal($in, 'category', ''),
            'agent' => manageVal($in, 'agent', 'f'),
            'note' => manageVal($in, 'note', ''),
            'status' => manageVal($in, 'status', 'active')
        );
        $fields = array_intersect_key($fields, array_flip($cols));
        if ($id > 0) {
            $set = array();
            $params = array();
            foreach ($fields as $k => $v) {
                $set[] = "`$k` = ?";
                $params[] = $v;
            }
            $params[] = $id;
            manageExec("UPDATE product SET " . implode(', ', $set) . " WHERE id = ?", $params);
        } else {
            if (in_array('one_buy_status', $cols, true)) {
                $fields['one_buy_status'] = '0';
            }
            if (in_array('hide_panel', $cols, true)) {
                $fields['hide_panel'] = '{}';
            }
            if (in_array('on_hold_test', $cols, true)) {
                $fields['on_hold_test'] = '0';
            }
            $keys = array_keys($fields);
            $sql = "INSERT INTO product (`" . implode('`,`', $keys) . "`) VALUES (" . implode(',', array_fill(0, count($keys), '?')) . ")";
            manageExec($sql, array_values($fields));
            $id = (int)managePdo()->lastInsertId();
        }
        manageJson(true, 'Saved', array('id' => $id));
        break;

    case 'product_delete':
        $id = manageInt($in, 'id', 0);
        if ($id < 1) {
            manageJson(false, 'id is required', array(), 422);
        }
        manageExec("DELETE FROM product WHERE id = ?", array($id));
        manageJson(true, 'Deleted', array());
        break;

    case 'invoices':
        $search = manageVal($in, 'search');
        $limit = manageInt($in, 'limit', 25);
        $offset = manageInt($in, 'offset', 0);
        if ($limit < 1) {
            $limit = 25;
        }
        if ($limit > 100) {
            $limit = 100;
        }
        if ($offset < 0) {
            $offset = 0;
        }
        $where = '';
        $params = array();
        if ($search !== '') {
            $where = 'WHERE id_invoice LIKE :s OR username LIKE :s OR id_user LIKE :s OR name_product LIKE :s';
            $params[':s'] = '%' . $search . '%';
        }
        $totalRows = manageRows("SELECT COUNT(*) AS c FROM invoice $where", $params);
        $total = (int)$totalRows[0]['c'];
        $stmt = managePdo()->prepare("SELECT id_invoice, id_user, username, name_product, price_product, Volume, Service_time, Service_location, time_sell FROM invoice $where ORDER BY time_sell DESC LIMIT $limit OFFSET $offset");
        $stmt->execute($params);
        $rows = $stmt->fetchAll(PDO::FETCH_ASSOC);
        manageJson(true, 'ok', array(
            'total' => $total,
            'limit' => $limit,
            'offset' => $offset,
            'invoices' => $rows
        ));
        break;

    case 'invoice_delete':
        $id = manageVal($in, 'id_invoice');
        if ($id === '') {
            manageJson(false, 'id_invoice is required', array(), 422);
        }
        manageExec("DELETE FROM invoice WHERE id_invoice = ?", array($id));
        manageJson(true, 'Deleted', array());
        break;

    case 'payments':
        $status = manageVal($in, 'status');
        $limit = manageInt($in, 'limit', 25);
        if ($limit < 1) {
            $limit = 25;
        }
        if ($limit > 100) {
            $limit = 100;
        }
        if (!manageTableExists('Payment_report')) {
            manageJson(true, 'ok', array('payments' => array(), 'total' => 0));
        }
        $where = '';
        $params = array();
        if ($status !== '') {
            $where = 'WHERE payment_Status = :s';
            $params[':s'] = $status;
        }
        $totalRows = manageRows("SELECT COUNT(*) AS c FROM Payment_report $where", $params);
        $stmt = managePdo()->prepare("SELECT id, id_user, id_order, time, price, Payment_Method, payment_Status, id_invoice FROM Payment_report $where ORDER BY time DESC LIMIT $limit");
        $stmt->execute($params);
        $rows = $stmt->fetchAll(PDO::FETCH_ASSOC);
        manageJson(true, 'ok', array(
            'total' => (int)$totalRows[0]['c'],
            'payments' => $rows
        ));
        break;

    case 'discounts':
        $rows = manageTableExists('Discount') ? manageRows("SELECT * FROM Discount ORDER BY id DESC") : array();
        manageJson(true, 'ok', array('discounts' => $rows));
        break;

    case 'discount_save':
        $id = manageInt($in, 'id', 0);
        $code = manageVal($in, 'code');
        $price = manageVal($in, 'price');
        $limituse = manageInt($in, 'limituse', 0);
        if ($code === '' || $price === '') {
            manageJson(false, 'code and price are required', array(), 422);
        }
        if ($id > 0) {
            manageExec("UPDATE Discount SET code = ?, price = ?, limituse = ? WHERE id = ?", array($code, $price, $limituse, $id));
        } else {
            manageExec("INSERT INTO Discount (code, price, limituse, limitused) VALUES (?, ?, ?, '0')", array($code, $price, $limituse));
            $id = (int)managePdo()->lastInsertId();
        }
        manageJson(true, 'Saved', array('id' => $id));
        break;

    case 'discount_delete':
        $id = manageInt($in, 'id', 0);
        if ($id < 1) {
            manageJson(false, 'id is required', array(), 422);
        }
        manageExec("DELETE FROM Discount WHERE id = ?", array($id));
        manageJson(true, 'Deleted', array());
        break;

    case 'settings':
        if (!manageTableExists('setting')) {
            manageJson(true, 'ok', array('settings' => array()));
        }
        $rows = manageRows("SELECT * FROM setting LIMIT 1");
        manageJson(true, 'ok', array('settings' => isset($rows[0]) ? $rows[0] : array()));
        break;

    case 'settings_save':
        $values = isset($in['values']) && is_array($in['values']) ? $in['values'] : array();
        if (!count($values)) {
            manageJson(false, 'values is required', array(), 422);
        }
        $cols = manageColumns('setting');
        $set = array();
        $params = array();
        foreach ($values as $k => $v) {
            if (!in_array($k, $cols, true) || is_array($v)) {
                continue;
            }
            $set[] = "`$k` = ?";
            $params[] = substr((string)$v, 0, 2000);
        }
        if (!count($set)) {
            manageJson(false, 'No valid setting key', array(), 422);
        }
        $exists = manageRows("SELECT COUNT(*) AS c FROM setting");
        if ((int)$exists[0]['c'] < 1) {
            manageExec("INSERT INTO setting () VALUES ()");
        }
        manageExec("UPDATE setting SET " . implode(', ', $set), $params);
        manageJson(true, 'Saved', array());
        break;

    case 'send':
        $chatId = manageVal($in, 'chat_id');
        $text = isset($in['text']) ? (string)$in['text'] : '';
        if ($chatId === '' || $text === '') {
            manageJson(false, 'chat_id and text are required', array(), 422);
        }
        $result = telegram('sendMessage', array(
            'chat_id' => $chatId,
            'text' => $text,
            'parse_mode' => 'HTML'
        ));
        if (is_array($result) && !empty($result['ok'])) {
            manageJson(true, 'Message sent', array('message_id' => $result['result']['message_id'] ?? null));
        }
        $desc = is_array($result) && isset($result['description']) ? $result['description'] : 'Telegram request failed';
        manageJson(false, $desc, array(), 502);
        break;

    default:
        manageJson(false, 'Unknown action', array(), 404);
}
