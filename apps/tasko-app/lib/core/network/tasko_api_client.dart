import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:hiddify/core/model/tasko_brand.dart';

/// Общий клиент API TASKO VPN с автоматическим переходом на fallback-хосты.
///
/// Использует только публичные эндпоинты: тарифы, пробный период, активация и
/// проверка лицензии. Секреты и реальные токены не логируются.
class TaskoApiClient {
  TaskoApiClient({Dio? dio, List<String>? baseUrls})
      : _dio = dio ?? Dio(),
        _baseUrls = <String>[
          TaskoBrand.api,
          ...TaskoBrand.apiFallbacks,
          ...?baseUrls,
        ].toSet().toList(growable: false);

  final Dio _dio;
  final List<String> _baseUrls;

  Future<Map<String, dynamic>> plans() => _get('/api/plans');
  Future<Map<String, dynamic>> activate(String token) =>
      _post('/api/activate', <String, dynamic>{'token': token});
  Future<Map<String, dynamic>> license(String token) =>
      _get('/api/license', query: <String, dynamic>{'token': token});
  Future<Map<String, dynamic>> trial() => _post('/api/trial', <String, dynamic>{});

  Future<Map<String, dynamic>> _get(String path, {Map<String, dynamic>? query}) async {
    Object? lastError;
    for (final base in _baseUrls) {
      try {
        final response = await _dio.get<Map<String, dynamic>>(
          '$base$path',
          queryParameters: query,
          options: Options(responseType: ResponseType.json, receiveTimeout: 5000),
        );
        if (response.data != null) return response.data!;
      } catch (error) {
        lastError = error;
      }
    }
    throw TaskoApiException('API недоступно на ${_baseUrls.length} адресах', lastError);
  }

  Future<Map<String, dynamic>> _post(String path, Map<String, dynamic> body) async {
    Object? lastError;
    for (final base in _baseUrls) {
      try {
        final response = await _dio.post<Map<String, dynamic>>(
          '$base$path',
          data: body,
          options: Options(responseType: ResponseType.json, sendTimeout: 5000, receiveTimeout: 5000),
        );
        if (response.data != null) return response.data!;
      } catch (error) {
        lastError = error;
      }
    }
    throw TaskoApiException('API недоступно на ${_baseUrls.length} адресах', lastError);
  }
}

class TaskoApiException implements Exception {
  const TaskoApiException(this.message, [this.cause]);

  final String message;
  final Object? cause;

  @override
  String toString() => 'TaskoApiException: $message';

  Map<String, dynamic> toJson() => <String, dynamic>{
        'message': message,
        if (cause != null) 'cause': cause.toString(),
      };
}

Map<String, dynamic> decodeTaskoJson(String body) =>
    json.decode(body) as Map<String, dynamic>;
