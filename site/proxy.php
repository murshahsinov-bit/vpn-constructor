<?php
declare(strict_types=1);

/**
 * Transparent reverse proxy for TASKO VPN public endpoints.
 * Routes /api/* and /sub/* from the Beget site to the Cloudflare edge worker.
 * Blocks admin and Telegram webhook paths.
 */

$edgeBase = getenv('TASKO_EDGE_BASE_URL');
if (!$edgeBase) {
    $edgeBase = 'https://taskovpn-edge.tabasaranbusinessman.workers.dev';
}
$edgeBase = rtrim($edgeBase, '/');

$requestUri = $_SERVER['REQUEST_URI'] ?? '/';
$path = parse_url($requestUri, PHP_URL_PATH) ?: '/';
$query = parse_url($requestUri, PHP_URL_QUERY);
$method = strtoupper($_SERVER['REQUEST_METHOD'] ?? 'GET');

// Block sensitive paths.
$blocked = [
    '#^/api/admin(?:/|$)#i',
    '#^/telegram/webhook(?:/|$)#i',
    '#^/api/site(?:/|$)#i', // site session/promo go through edge; keep allowed? No, site uses /api/site - allowed by /api/*
];
$blocked = [
    '#^/api/admin(?:/|$)#i',
    '#^/telegram/webhook(?:/|$)#i',
];
foreach ($blocked as $pattern) {
    if (preg_match($pattern, $path)) {
        http_response_code(403);
        header('Content-Type: text/plain; charset=utf-8');
        echo 'Forbidden';
        exit;
    }
}

// Only proxy /api/* and /sub/*.
if (!preg_match('#^/(api|sub)(?:/|$)#i', $path)) {
    http_response_code(404);
    header('Content-Type: text/plain; charset=utf-8');
    echo 'Not Found';
    exit;
}

$target = $edgeBase . $path . ($query ? ('?' . $query) : '');

$headers = [];
$forwardHeaderNames = [
    'content-type', 'content-length', 'accept', 'accept-language',
    'user-agent', 'authorization', 'x-admin-token', 'x-forwarded-for',
    'x-forwarded-proto', 'x-real-ip', 'if-none-match', 'if-modified-since',
    'range',
];
$serverHeaderMap = [
    'content-type' => 'CONTENT_TYPE',
    'content-length' => 'CONTENT_LENGTH',
];

foreach ($forwardHeaderNames as $name) {
    $serverKey = $serverHeaderMap[$name] ?? 'HTTP_' . strtoupper(str_replace('-', '_', $name));
    if (isset($_SERVER[$serverKey]) && $_SERVER[$serverKey] !== '') {
        $headers[] = $name . ': ' . $_SERVER[$serverKey];
    }
}

// Preserve original host context for edge logging/routing if needed.
$headers[] = 'X-Forwarded-Host: ' . ($_SERVER['HTTP_HOST'] ?? 'murshab0.beget.tech');
$headers[] = 'X-Forwarded-Proto: ' . ((!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off') ? 'https' : 'http');
$clientIp = $_SERVER['REMOTE_ADDR'] ?? '';
if ($clientIp) {
    $headers[] = 'X-Forwarded-For: ' . $clientIp;
}

$body = file_get_contents('php://input');

$ch = curl_init($target);
curl_setopt($ch, CURLOPT_CUSTOMREQUEST, $method);
curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
curl_setopt($ch, CURLOPT_HEADER, true);
curl_setopt($ch, CURLOPT_FOLLOWLOCATION, false);
curl_setopt($ch, CURLOPT_TIMEOUT, 30);
curl_setopt($ch, CURLOPT_CONNECTTIMEOUT, 10);
curl_setopt($ch, CURLOPT_HTTPHEADER, $headers);
curl_setopt($ch, CURLOPT_PROTOCOLS, CURLPROTO_HTTPS);
curl_setopt($ch, CURLOPT_REDIR_PROTOCOLS, CURLPROTO_HTTPS);
if (!in_array($method, ['GET', 'HEAD'], true)) {
    curl_setopt($ch, CURLOPT_POSTFIELDS, $body !== false ? $body : '');
} elseif ($body !== false && $body !== '') {
    curl_setopt($ch, CURLOPT_POSTFIELDS, $body);
}

$response = curl_exec($ch);
if ($response === false) {
    http_response_code(502);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['error' => 'bad_gateway', 'detail' => 'edge_unreachable'], JSON_UNESCAPED_UNICODE);
    curl_close($ch);
    exit;
}

$status = curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
$headerSize = curl_getinfo($ch, CURLINFO_HEADER_SIZE);
curl_close($ch);

$rawHeaders = substr($response, 0, $headerSize);
$responseBody = substr($response, $headerSize);

$hopByHop = [
    'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
    'te', 'trailer', 'transfer-encoding', 'upgrade', 'content-length',
];
$passHeaders = [
    'content-type', 'cache-control', 'expires', 'pragma', 'etag', 'last-modified',
    'location', 'subscription-userinfo', 'profile-title', 'profile-update-interval',
    'profile-web-page-url', 'support-url', 'announce', 'announce-url', 'content-disposition',
    'access-control-allow-origin', 'access-control-allow-methods', 'access-control-allow-headers',
    'access-control-expose-headers', 'www-authenticate', 'retry-after',
];

http_response_code($status);
$sent = [];
foreach (preg_split("/\r\n|\n|\r/", $rawHeaders) as $line) {
    if (strpos($line, ':') === false) continue;
    [$name, $value] = explode(':', $line, 2);
    $nameLower = strtolower(trim($name));
    $value = trim($value);
    if ($nameLower === '' || in_array($nameLower, $hopByHop, true)) continue;
    if (in_array($nameLower, $passHeaders, true) || str_starts_with($nameLower, 'x-')) {
        header($name . ': ' . $value, false);
        $sent[$nameLower] = true;
    }
}
if (!isset($sent['content-type'])) {
    header('Content-Type: application/octet-stream');
}

echo $responseBody;
