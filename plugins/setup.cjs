try {
  require('./plugins/devflow/bridge.cjs').setup(...process.argv.slice(2))
  console.log('DevFlow 本机连接配置已创建。请在宿主中检查连接。')
} catch (error) {
  console.error(error.code === 'EEXIST' ? '已有配置，未覆盖。' : '请核对个人 Key 文件路径、文件权限与平台可信来源。')
  process.exitCode = 1
}
