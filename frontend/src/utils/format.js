// 格式化工具函数

// 格式化时间戳为友好格式
function formatTime(timestamp) {
  if (!timestamp) return '—';

  const date = new Date(timestamp);
  const now = new Date();
  const isToday = date.toDateString() === now.toDateString();

  if (isToday) {
    // 今天只显示时间
    return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
  } else {
    // 其他日期显示 MM-DD HH:mm
    return date.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' }) + ' ' +
           date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
  }
}

// 格式化完整日期时间
function formatDateTime(timestamp) {
  if (!timestamp) return '—';
  const date = new Date(timestamp);
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit'
  });
}

// 格式化文件大小
function formatFileSize(bytes) {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let size = bytes;
  let unitIndex = 0;

  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex++;
  }

  return `${size.toFixed(2)} ${units[unitIndex]}`;
}

// 格式化数字（千分位）
function formatNumber(num) {
  if (num == null) return '—';
  return num.toLocaleString('zh-CN');
}

// 导出供全局使用
window.formatTime = formatTime;
window.formatDateTime = formatDateTime;
window.formatFileSize = formatFileSize;
window.formatNumber = formatNumber;
