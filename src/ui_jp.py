"""
日本語UI定義
すべてのUI文字列をクラスのメンバ変数として定義
VSCodeの補完が効く形式
"""


class UIText:
    """UI文字列定義クラス"""
    
    class menu:
        """メニューバー"""
        file = 'ファイル(&F)'
        tool = 'ツール(&E)'
        language = 'Language(&L)'
        help = 'ヘルプ(&H)'
        
        # ファイルメニュー
        base_config = '基本設定(&C)...'
        obs_config = 'OBS制御設定(&O)...'
        save_image = '画像保存(&S)'
        exit = '終了(&X)'
        
        # ツールメニュー
        tweet = '成果をツイート(&T)...'
        score_viewer = 'スコアビューワ起動(&S)'
        write_bpi_csv = 'BPI Manager用csvを書き出す(開発中)(&B)...'
        
        # 言語メニュー
        japanese = '日本語'
        english = 'English'
        
        # ヘルプメニュー
        about = 'バージョン情報(&A)'
        documentation = 'ドキュメント(&D)'
    
    class window:
        """ウィンドウタイトル"""
        main_title = 'Siren 6 Helper'
        settings_title = '基本設定'
        obs_title = 'OBS制御設定'
        about_title = 'バージョン情報'
        major_update_title = 'バージョンアップについての確認'
        import_v2_config_title = 'v2設定のインポート'
    
    class dialog:
        """ダイアログ"""
        ok = 'OK'
        cancel = 'キャンセル'
        apply = '適用'
        close = '閉じる'
        yes = 'はい'
        no = 'いいえ'
        browse = '参照...'
        select_image_path = '画像保存先フォルダを選択'
    
    class tab:
        """設定ダイアログのタブ"""
        feature = '機能設定'
        overlay = 'オーバーレイ'
        voicevox = 'VOICEVOX連携'
        music_pack = '楽曲パック'
        image_save = '画像保存'
        data_import = 'データ登録'
        rival = 'ライバル'
    
    class feature:
        """機能設定タブ"""
        tweet_group = 'ツイート機能'
        enable_autotweet = '終了時の自動ツイートを有効にする'
        enable_judge = '判定部分を含める'
        enable_folder_updates = 'フォルダごとの更新数を表示(開発中)'
        
        other_group = 'その他'
        image_save_path = '画像保存先:'
        image_save_format = '画像保存形式:'
        image_save_format_png = 'PNG（高画質・大きめ）'
        image_save_format_jpg = 'JPG（小さめ）'
        auto_capture_enabled = '自動キャプチャを有効にする'
        auto_capture_on_floor_change = 'フロア移動直後'
        auto_capture_floor_interval_all = '全フロア'
        auto_capture_floor_interval_5 = '5Fごと'
        auto_capture_floor_interval_10 = '10Fごと'
        auto_capture_floor_interval_25 = '25Fごと'
        auto_capture_on_adventure_result = '冒険の結果'
        autoload_offset = '自動読み込みオフセット:'
        websocket_port = 'データ表示用port:'
        http_server_enabled = 'HTTPブラウザ表示を有効にする'
        http_server_port = 'HTTP port:'
        http_server_interface = 'HTTP表示NIC:'
        http_server_interface_auto = '自動選択'
        http_server_interface_missing = '現在未検出'
        obs_enabled = 'OBS連携を有効にする'
        capture_mode = 'ゲーム画面取得方法:'
        capture_mode_none = '自動取得なし'
        capture_mode_obs = 'OBS経由'
        capture_mode_direct = '直接取得(従来API・Steam版のみ)'
        capture_mode_fullscreen = 'DXGI直接取得(dxcam・Steam版のみ)'
        capture_mode_spout = 'Spout経由'
        spout_sender = 'Spoutフィルタ送信名:'
        spout_sender_tip = 'OBSのSpout Filterに設定した送信名と一致させてください。空欄の場合はSpout_OBS_Filterを使用します。'
        obs_capture_interval = '画面取得間隔:'
        capture_resolution = '画面取得解像度:'
        capture_resolution_fullhd = 'FullHD (1920x1080)'
        capture_resolution_halfhd = '960x540'
        keep_on_top = '常に最前面表示する'
        debug_mode = 'デバッグモード（ログファイル・OCR確認画像を出力する）'
        main_font_size = 'メイン画面のフォントサイズ:'
        dosukoi_alert_group = 'OCR設定'
        dungeon_ocr_enabled = 'フロア識別を有効にする'
        shop_ocr_enabled = '価格識別を有効にする'
        dosukoi_alert_enabled = 'ドスコイアラートを有効にする'
        dosukoi_alert_volume = 'アラート音量:'
        dosukoi_alert_threshold = 'ドスコイアラートしきい値:'
        entou_alert_enabled = '遠投状態アラートを有効にする'
        alert_output = 'アラートの出力先:'
        alert_output_sound = '警告音'
        alert_output_voicevox = 'VOICEVOX'

    class overlay:
        basic_group = '基本設定'
        items_group = '表示するパーツ'
        enable = 'ゲーム画面へのオーバーレイを有効にする'
        monsters = '2フロア分のモンスター一覧'
        shop_price = '価格識別候補'
        shop_price_size = '表示サイズ:'
        size_small = '小'
        size_medium = '中'
        size_large = '大'
        alerts = 'ドスコイ・遠投時の警告帯'
        visible_in_capture = 'スクリーンショットや配信にもオーバーレイを写す（画面取得が「直接取得」の時だけ）'
        help = 'ゲームウィンドウ上にクリック透過の小型表示を重ねます。全体を無効にしても各パーツの選択は保持され、設定保存後すぐに反映されます。'

    class voice:
        basic_group = 'VOICEVOX設定'
        items_group = '音声案内する場面'
        test = 'テスト再生'
        test_failed_title = 'VOICEVOXテスト再生エラー'
        test_failed = 'テスト音声を再生できませんでした。\n\n{error}'
        url = 'VOICEVOX接続先URL:'
        speaker = '音声のスタイルID:'
        timeout = '通信タイムアウト:'
        timeout_suffix = ' 秒'
        output_device = '再生先デバイス:'
        system_default = 'システムの既定'
        output_unavailable = '保存済みのデバイス（未接続）'
        volume = '音量:'
        pan = '定位（左 -100 ～ 右 +100）:'
        pan_tip = '0で中央、-100で左のみ、100で右のみから再生します。'
        startup = 'アプリを起動した時'
        shutdown = 'アプリを終了する時'
        errors = 'アプリでエラーが発生した時'
        dosukoi_alert = '満腹度が減少している時'
        entou_alert = '遠投状態になった時'
        capture_saved = 'キャプチャ画像を保存した時'
        shop_price = '価格を識別した時'
        help = 'VOICEVOXを起動してから使用してください。GPU対応環境では、VOICEVOX側のエンジンモードをGPUにすることを推奨します。設定は保存後すぐに反映されます。デバイスの接続状態を変更した場合は、設定画面を開き直してください。'
    
    class music_pack:
        """楽曲パック設定タブ"""
        description = '集計対象とする楽曲パックを選択してください'
        select_all = '全選択'
        deselect_all = '全解除'
    
    class image_save:
        """画像保存設定タブ"""
        condition_group = '画像保存条件'
        always = '常に保存'
        only_updates = '更新時のみ保存'
        never = '保存しない'
        
        rivalarea_group = 'ライバル欄の編集'
        rivalarea_invalid = '編集しない'
        rivalarea_mosaic = 'モザイク'
        rivalarea_cut = 'カット'
        # rivalarea_hide = '非表示にする'
        # rivalarea_custom = 'カスタム画像で置換'
        
        other_group = 'その他'
        write_statistics = '統計情報を書き込む'
    
    class data_import:
        """データ登録タブ"""
        from_images_group = '保存済みのリザルト画像から登録'
        from_images_button = 'フォルダから画像を読み込んで登録'
        from_images_description = '保存済みのリザルト画像からプレーログを登録します'
        from_images_dialog_description = 'リザルト画像のフォルダを選択'
        
        from_pkl_group = 'v2のalllog.pklから登録'
        from_pkl_button = 'alllog.pklを選択して登録'
        from_pkl_description = 'v2で出力したalllog.pklからプレーログを登録します'
        from_pkl_dialog_description = 'alllog.pklを選択してください'
        
        cancel_button = 'キャンセル'
        processing = '処理中...'
        completed_format = '完了: {total}件中{registered}件を登録しました'
        error_format = 'エラー: {message}'
    
    class rival:
        """ライバル設定タブ"""
        rival_group = 'ライバル登録'
        rival_description = 'ライバルのinf_score.csvのGoogle Drive共有URLを登録してください'
        name_label = '名前'
        url_label = 'URL'
        add_button = '追加'
        remove_button = '削除'
        csv_export_group = 'CSV出力先'
        csv_export_description = 'inf_score.csvの出力先フォルダ (空欄の場合はアプリのルート)'
        select_csv_export_path = 'CSV出力先フォルダを選択'

    class message:
        """メッセージ"""
        language_changed = '言語を変更しました。アプリケーションを再起動します...'
        config_saved = '設定を保存しました'
        restart_required = '設定を反映するには、アプリケーションを再起動してください'
        confirm_restart = '言語設定を変更します。アプリケーションを再起動しますか？'
        select_action = 'アクションを選択してください'
        select_timing = '実行タイミングを選択してください'
        select_scene_and_source = '対象シーンと対象ソースを選択してください'
        select_next_scene = '切り替え先シーンを選択してください'
        failed_add_setting = '設定の追加に失敗しました:\n{e}'
        select_setting_to_remove = '削除する設定を選択してください'
        ask_remove_all_settings = 'すべての制御設定を削除しますか?\n(監視対象ソースは削除されません)'
        removed_all_settings = "すべての制御設定を削除しました\n(監視対象ソースは保持されています)"
        reconnected_to_obs = 'OBSに再接続しました'
        failed_reconnection_to_obs = 'OBSへの再接続に失敗しました'
        failed_reconnection_to_obs_with_error = 'OBSへの再接続に失敗しました:\n{e}'
        target_source_removed = '監視対象ソースをクリアしました'

        major_update = '本アプリはv3へとメジャーアップデートされました。\n\n'
        major_update += '注意\n従来のHTMLファイルは使えません。\nv3のHTMLはtemplateフォルダにあります。再設定をお願いします。\n\n'
        major_update += 'v2でのプレーログは基本設定のデータ登録タブからインポート可能です。\n'
        major_update += 'alllog.pklからのコンバートよりも、リザルト画像からの取り込みがより確実です。'

        ask_import_v2_config = 'v2の設定をインポートしますか? \n(OBS自動制御設定など一部の設定は引き継げません)'
        notify_rename_v2_config = 'インポート済みのv2の設定ファイルをリネームしました。\nalllog.pkl -> alllog.pkl.bak'

        error_title = 'エラー'
        warning_title = '警告'
        info_title = '情報'
        confirm_title = '確認'
        completed_title = '完了'
        success = '成功'

    class status:
        """ステータスバー"""
        ready = '準備完了'
        processing = '処理中...'
        saved = '保存しました'
        loading = '読み込み中...'
        canceling = 'キャンセル中...'
    
    class button:
        """ボタン"""
        ok = 'OK'
        cancel = 'キャンセル'
        clear = 'クリア'
        start = '開始'
        stop = '停止'
        pause = '一時停止'
        resume = '再開'
        reset = 'リセット'
        save = '保存'
        load = '読み込み'
        refresh = '更新'
        reconnect = '再接続'
        add_setting = '設定を追加'
        delete_selected_setting = '選択した設定を削除'
        delete_all_settings = 'すべて削除'

    class obs:
        '''OBS関連のメッセージ'''
        connection_state = 'OBS接続状態'
        status_connected = '接続中'
        status_connection_failed = '接続失敗'
        status_disconnected = '切断しました'
        status_lost = '切断されました'
        status_reconnect_failed = '再接続失敗'
        status_reconnecting = '再接続中...'
        status_reconnected = '再接続成功'
        not_configured = "設定が完了していません"
        not_connected  = "未接続"
        no_source = "監視対象ソース未設定"
        connected = '接続中'
        spout_waiting_for_frame = '接続中・映像待ち'
        disabled = 'OBS連携OFF'

        # 制御設定ダイアログ関連
        websocket_group = 'OBS WebSocket接続設定'
        websocket_host = 'ホスト:'
        websocket_port = 'ポート:'
        websocket_password = 'パスワード:'
        scene_collection_group = 'シーンコレクション設定'
        scene_collection_label = 'シーンコレクション:'
        scene_collection_not_set = '(未設定)'
        target_source_group = '監視対象ソース'
        target_source_not_set = '未設定'
        target_source_label = '現在の監視対象:'
        new_settings_group = '新しい制御設定を追加'
        new_settings_action = 'アクション:'
        new_settings_timing = '実行タイミング:'
        new_settings_target_scene = '対象シーン:'
        new_settings_source = '対象ソース:'
        new_settings_next_scene = '切り替え先シーン:'
        registered_group = '登録済み制御設定'
        timing = '実行タイミング'
        action = 'アクション'
        scene = '対象シーン'
        source = '対象ソース'
        setting_complete = '設定完了'
        source_configured = "監視対象ソースを '{target_source}' に設定しました"


    class obs_timing:
        '''OBS制御設定におけるタイミング'''
        app_start = "アプリ起動時"
        app_end = "アプリ終了時"
        dosukoi_alert = "ドスコイアラート状態"
        entou_alert = "遠投状態"

    class obs_action:
        '''OBS制御設定におけるアクション'''
        show_source = "ソースを表示"
        hide_source = "ソースを非表示"
        switch_scene = "シーンを切り替え"
        set_monitor_source = "監視対象ソース指定"
        autosave_source = "キャプチャを自動保存"

    class main:
        '''main window'''
        other_info = 'その他の情報'
        capture_state = '画面取得状態:'
        ontime = '起動時間:'
        capture_count = '取得回数:'
        last_capture = '最終取得時刻:'
        waiting_capture = '待機中'
        capture_ok = '取得中'
        capture_failed = '取得失敗'
        save_image = '画像保存 (F6)'
        status_ready = '準備完了'

    class mode:
        '''検出モード用'''
        init = '-'
        play = 'プレイ画面'
        result = 'リザルト画面'
        select = '選曲画面'
        option = 'オプション画面'
