import * as loginFn from './product/functions/auth/login.js';
import * as logoutFn from './product/functions/auth/logout.js';
import * as checkFn from './product/functions/auth/check.js';
import * as callbackFn from './product/functions/auth/callback.js';
import * as sendOtpFn from './product/functions/auth/send-otp.js';
import * as verifyOtpFn from './product/functions/auth/verify-otp.js';
import * as notifySarFn from './product/functions/auth/notify-sar.js';
import * as apiKeyFn from './product/functions/api/key.js';
import * as apiTankerQueueFn from './product/functions/api/v1/tanker-queue.js';
import * as apiStorageDailyFn from './product/functions/api/v1/storage/daily.js';
import * as apiStorageWeeklyFn from './product/functions/api/v1/storage/weekly.js';
import * as apiStorageMetricsFn from './product/functions/api/v1/storage/metrics.js';
import * as apiTanksFn from './product/functions/api/v1/tanks.js';
import * as apiQatarLngFn from './product/functions/api/v1/qatar-lng.js';
import * as requestAccessFn from './product/functions/api/request-access.js';

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/$/, '') || '/';
    const context = { request, env, ctx, params: {} };

    if (path === '/auth/login')      return loginFn.onRequest(context);
    if (path === '/auth/logout')     return logoutFn.onRequest(context);
    if (path === '/auth/check')      return checkFn.onRequest(context);
    if (path === '/auth/callback')   return callbackFn.onRequest(context);
    if (path === '/auth/send-otp')   return sendOtpFn.onRequest(context);
    if (path === '/auth/verify-otp') return verifyOtpFn.onRequest(context);
    if (path === '/auth/notify-sar') return notifySarFn.onRequest(context);

    if (path === '/api/key')                  return apiKeyFn.onRequest(context);
    if (path === '/api/request-access')       return requestAccessFn.onRequest(context);
    if (path === '/api/v1/tanker-queue')      return apiTankerQueueFn.onRequest(context);
    if (path === '/api/v1/storage/daily')     return apiStorageDailyFn.onRequest(context);
    if (path === '/api/v1/storage/weekly')    return apiStorageWeeklyFn.onRequest(context);
    if (path === '/api/v1/storage/metrics')   return apiStorageMetricsFn.onRequest(context);
    if (path === '/api/v1/tanks')             return apiTanksFn.onRequest(context);
    if (path === '/api/v1/qatar-lng')         return apiQatarLngFn.onRequest(context);

    // The public monitor page was retired: send old links to the landing page
    if (path === '/monitor')    return Response.redirect(url.origin + '/', 301);
    if (path === '/zh/monitor') return Response.redirect(url.origin + '/zh', 301);
    // The LNG section was folded into one page, /lng, in January 2027: old pages go to the matching block
    const lngMoved = { '/lng/flows': '#cargoes', '/lng/europe': '#europe', '/lng/asia': '#cargoes', '/lng/suppliers': '#supply', '/lng/balance': '#moreData' };
    if (lngMoved[path]) return Response.redirect(url.origin + '/lng' + lngMoved[path], 301);
    // The separate access page was folded into the landing page (pricing and request form live there)
    if (path === '/access' || path === '/access/') return Response.redirect(url.origin + '/#pricing', 301);

    const ua = request.headers.get('User-Agent') || '';
    const forceDesktop = url.searchParams.get('desktop') === '1';
    const isMobile = !forceDesktop && /Mobi|Android|iPhone|iPad/i.test(ua);

    // app.oilradar.io → serve product pages
    const host = request.headers.get('host') || url.hostname;
    if (host === 'app.oilradar.io' && (path === '/' || path === '')) {
      const appUrl = new URL(request.url);
      appUrl.pathname = '/product/index.html';
      return env.ASSETS.fetch(new Request(appUrl.toString()));
    }

    // Mobile device routing — serve mobile HTML for all public pages
    if (isMobile) {
      const mobileMap = {
        '/dashboard':     '/product/dashboard.html',
        '/':              '/marketing/mobile-index.html',
        '/team':          '/marketing/mobile-team.html',
        '/tanks':         '/marketing/mobile-tanks.html',
        '/bosphorus':     '/marketing/mobile-bosphorus.html',
        '/dardanelles':   '/marketing/mobile-dardanelles.html',
        '/bab-el-mandeb':  '/marketing/mobile-bab-el-mandeb.html',
        '/zh':            '/marketing/zh-index.html',
        '/zh/gas-storage':'/marketing/zh-gas-storage.html',
        '/zh/team':       '/marketing/zh-team.html',
        '/zh/dashboard':  '/product/zh-dashboard.html',
      };
      const mobilePath = mobileMap[path];
      if (mobilePath) {
        const mUrl = new URL(request.url);
        mUrl.pathname = mobilePath;
        return env.ASSETS.fetch(new Request(mUrl.toString()));
      }
    }

    // Desktop routing
    const desktopMap = {
      '/':              '/marketing/index.html',
      '/gas-storage':   '/marketing/gas-storage.html',
      '/team':          '/marketing/team.html',
      '/tanks':         '/marketing/tanks.html',
      '/bosphorus':     '/marketing/bosphorus.html',
      '/dardanelles':   '/marketing/dardanelles.html',
      '/bab-el-mandeb':  '/marketing/bab-el-mandeb.html',
      '/dashboard':      '/product/dashboard.html',
      '/dashboard.html':'/product/dashboard.html',
      '/app':           '/product/index.html',
      '/tutorial':      '/product/tutorial.html',
      '/zh':            '/marketing/zh-index.html',
      '/zh/gas-storage':'/marketing/zh-gas-storage.html',
      '/zh/team':       '/marketing/zh-team.html',
      '/zh/dashboard':  '/product/zh-dashboard.html',
    };
    const desktopPath = desktopMap[path];
    if (desktopPath) {
      const dUrl = new URL(request.url);
      dUrl.pathname = desktopPath;
      return env.ASSETS.fetch(new Request(dUrl.toString()));
    }

    return env.ASSETS.fetch(request);
  }
};
