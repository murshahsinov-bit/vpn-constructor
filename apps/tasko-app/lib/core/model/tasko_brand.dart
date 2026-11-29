import 'package:flutter/material.dart';

/// Единые параметры бренда TASKO VPN для всех desktop/mobile-клиентов.
abstract final class TaskoBrand {
  static const String name = 'TASKO VPN';
  static const String scheme = 'taskovpn';

  static const Color background = Color(0xFF090D16);
  static const Color card = Color(0xFF111827);
  static const Color accent = Color(0xFF10B981);
  static const Color border = Color(0x14FFFFFF);

  static const String api = 'https://vpn-auth.de1.netrun.io';
  static const List<String> apiFallbacks = [
    'https://taskovpn.duckdns.org',
    'https://taskovpn.212-193-3-178.nip.io',
    'https://tasko.212-193-3-178.nip.io',
    'https://taskovpn.212.193.3.178.sslip.io',
  ];

  /// Десктоп: честно ведём на бесплатный открытый v2rayN, а не на несуществующие сборки.
  static const String releases =
      'https://github.com/2dust/v2rayN/releases/latest';
  static const String incy = 'https://incy.app';
  static const String apk = '$api/download';
  static const String bot = 'https://t.me/taskovpnbot';
  static const String channel = 'https://t.me/taskovpn_official';

  static String activationLink(String token) =>
      '$scheme://activate?token=${Uri.encodeQueryComponent(token)}';

  static ThemeData theme() => ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(
          seedColor: accent,
          brightness: Brightness.dark,
          surface: background,
        ),
        scaffoldBackgroundColor: background,
        cardColor: card,
        dividerColor: border,
      );
}
